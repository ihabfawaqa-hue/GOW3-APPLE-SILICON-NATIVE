// SPDX-License-Identifier: GPL-2.0-or-later
// Port probe (not upstream): translates the captured GoW3 draw's vertex and pixel shaders
// through the vendored recompiler, then SPIR-V, then SPIRV-Cross MSL.
//
// usage: recomp_probe <capture-dir> <out-dir>
//   <capture-dir> is a gpu-captures directory from a bounded run (draw_largest_*.bin).
//   <out-dir> receives vs.spv / vs.metal / ps.spv / ps.metal.

#include <array>
#include <cstdio>
#include <cstdlib>
#include <fstream>
#include <iterator>
#include <span>
#include <sstream>
#include <string>
#include <vector>

#include "common/types.h"
#include "port/guest_memory.h"
#include "shader_recompiler/backend/bindings.h"
#include "shader_recompiler/backend/spirv/emit_spirv.h"
#include "shader_recompiler/info.h"
#include "shader_recompiler/params.h"
#include "shader_recompiler/profile.h"
#include "shader_recompiler/recompiler.h"
#include "shader_recompiler/runtime_info.h"
#include "capture_info.h"

#include "spirv_msl.hpp"

namespace {

// Guest memory captured with the draw (draw_largest.json). Addresses are the guest VAs the
// shaders use; each region is the captured byte window at that address.
struct Region {
    u64 base;
    std::vector<u8> bytes;
};
std::vector<Region> g_regions;

std::vector<u8> ReadFile(const std::string& path) {
    std::ifstream in(path, std::ios::binary);
    if (!in) {
        std::fprintf(stderr, "[probe] cannot read %s\n", path.c_str());
        std::exit(1);
    }
    return std::vector<u8>(std::istreambuf_iterator<char>(in), {});
}

void WriteFile(const std::string& path, const void* data, size_t size) {
    std::ofstream out(path, std::ios::binary);
    out.write(static_cast<const char*>(data), static_cast<std::streamsize>(size));
}

} // namespace

namespace Shader {

const void* GuestToHost(u64 guest_addr) {
    for (const auto& region : g_regions) {
        if (guest_addr >= region.base && guest_addr < region.base + region.bytes.size()) {
            return region.bytes.data() + (guest_addr - region.base);
        }
    }
    std::fprintf(stderr, "[probe] unmapped guest address 0x%llx\n",
                 static_cast<unsigned long long>(guest_addr));
    std::abort();
}

} // namespace Shader

namespace {

bool Translate(const char* name, Shader::HwStage hw_stage, Shader::SwStage sw_stage,
               const std::vector<u8>& code_bytes, const std::array<u32, 16>& user_data,
               const std::string& out_dir) {
    const std::span<const u32> code{reinterpret_cast<const u32*>(code_bytes.data()),
                                    code_bytes.size() / sizeof(u32)};
    const Shader::ShaderParams params{
        .user_data = std::span<const u32, 16>{user_data},
        .code = code,
        .hash = 0x5eed0000ULL,
    };

    Shader::Info info{hw_stage, sw_stage, params};
    Shader::RuntimeInfo runtime_info{};
    runtime_info.sw_stage = sw_stage;
    runtime_info.hw_stage = hw_stage;
    runtime_info.props.num_user_data = 16;
    if (hw_stage == Shader::HwStage::Fragment) {
        // Color target 0 as a plain R8G8B8A8 unorm surface with identity swizzle. Without an
        // export format the translator drops the export, so the MSL body would be empty.
        auto& mrt0 = runtime_info.hw.fs.color_buffers[0];
        mrt0.data_format = AmdGpu::DataFormat::Format8_8_8_8;
        mrt0.num_format = AmdGpu::NumberFormat::Unorm;
        mrt0.export_format = AmdGpu::ShaderExportFormat::ABGR_FP16;
        mrt0.swizzle.array = {AmdGpu::CompSwizzle::Red, AmdGpu::CompSwizzle::Green,
                              AmdGpu::CompSwizzle::Blue, AmdGpu::CompSwizzle::Alpha};
    }

    Shader::Profile profile{};
    // Match the vendored renderer's production pipeline profile (SPIR-V 1.6), rather than
    // Sirit's default 1.0 profile. Keep device features explicit: this offline translator
    // cannot claim that MoltenVK supports an optional feature.
    profile.supported_spirv = 0x00010600;
    profile.subgroup_size = 32;

    Shader::Pools pools;
    Shader::IR::Program program =
        Shader::TranslateProgram(code, pools, info, runtime_info, profile);
    std::printf("[probe] %s: translated %zu dwords, %zu blocks, buffers=%zu images=%zu "
                "samplers=%zu uses_dma=%d readconst=0x%x fetch=%d\n",
                name, code.size(), program.blocks.size(), info.buffers.size(),
                info.images.size(), info.samplers.size(), info.uses_dma,
                static_cast<unsigned>(info.readconst_types), info.has_fetch_shader);
    for (size_t index = 0; index < info.buffers.size(); ++index) {
        const auto& resource = info.buffers[index];
        const auto sharp = resource.GetSharp(info);
        std::printf("[probe] %s buffer[%zu]: type=%u guest=%d addr=0x%llx stride=%u "
                    "records=%u size=%u format=%u number=%u\n",
                    name, index, static_cast<unsigned>(resource.buffer_type),
                    resource.IsSpecial() ? 0 : 1,
                    static_cast<unsigned long long>(sharp.base_address),
                    static_cast<unsigned>(sharp.GetStride()),
                    static_cast<unsigned>(sharp.num_records),
                    static_cast<unsigned>(sharp.GetSize()),
                    static_cast<unsigned>(sharp.data_format),
                    static_cast<unsigned>(sharp.num_format));
    }
    bool resource_dependencies_match = false;
    if (hw_stage == Shader::HwStage::Vertex) {
        std::array<bool, 4> matched_slots{};
        std::array<int, 4> shader_bindings{};
        shader_bindings.fill(-1);
        size_t guest_resource_count = 0;
        size_t matched_resource_count = 0;
        std::vector<AmdGpu::Buffer> guest_resources;
        for (const auto& resource : info.buffers) {
            if (resource.IsSpecial()) continue;
            ++guest_resource_count;
            const auto sharp = resource.GetSharp(info);
            guest_resources.push_back(sharp);
            for (const auto& captured : CaptureInputs::kVsBufferResources) {
                if (captured.address == sharp.base_address && captured.stride == sharp.GetStride() &&
                    captured.records == sharp.num_records &&
                    captured.data_format == sharp.data_format &&
                    captured.number_format == sharp.num_format &&
                    captured.saved_bytes == captured.requested_bytes &&
                    !matched_slots[captured.slot]) {
                    matched_slots[captured.slot] = true;
                    shader_bindings[captured.slot] = static_cast<int>(guest_resource_count - 1);
                    ++matched_resource_count;
                    std::printf("[probe] VS guest resource at 0x%llx matches capture slot %u "
                                "(%llu/%llu bytes)\n",
                                static_cast<unsigned long long>(sharp.base_address), captured.slot,
                                static_cast<unsigned long long>(captured.saved_bytes),
                                static_cast<unsigned long long>(captured.requested_bytes));
                    break;
                }
            }
        }

        resource_dependencies_match = !CaptureInputs::kVsBufferResources.empty() &&
            guest_resource_count == CaptureInputs::kVsBufferResources.size() &&
            matched_resource_count == CaptureInputs::kVsBufferResources.size();
        std::ostringstream resource_report;
        resource_report << "{\n  \"status\": \""
                        << (resource_dependencies_match ? "PASS" :
                            (CaptureInputs::kVsBufferResources.empty() ? "NOT_CAPTURED" : "FAIL"))
                        << "\",\n  \"capture_resource_count\": "
                        << CaptureInputs::kVsBufferResources.size()
                        << ",\n  \"recompiler_guest_resource_count\": " << guest_resource_count
                        << ",\n  \"matched_count\": " << matched_resource_count
                        << ",\n  \"resources\": [\n";
        for (size_t i = 0; i < CaptureInputs::kVsBufferResources.size(); ++i) {
            const auto& captured = CaptureInputs::kVsBufferResources[i];
            resource_report << "    {\"slot\": " << captured.slot
                            << ", \"guest_address\": \"0x" << std::hex << captured.address
                            << std::dec << "\", \"stride\": " << captured.stride
                            << ", \"records\": " << captured.records
                            << ", \"data_format\": " << captured.data_format
                            << ", \"number_format\": " << captured.number_format
                            << ", \"requested_bytes\": " << captured.requested_bytes
                            << ", \"saved_bytes\": " << captured.saved_bytes
                            << ", \"shader_binding\": " << shader_bindings[captured.slot]
                            << ", \"complete\": "
                            << (captured.saved_bytes == captured.requested_bytes ? "true" : "false")
                            << ", \"recompiler_match\": "
                            << (matched_slots[captured.slot] ? "true" : "false") << "}"
                            << (i + 1 == CaptureInputs::kVsBufferResources.size() ? "\n" : ",\n");
        }
        resource_report << "  ],\n  \"recompiler_resources\": [\n";
        for (size_t i = 0; i < guest_resources.size(); ++i) {
            const auto& sharp = guest_resources[i];
            resource_report << "    {\"guest_address\": \"0x" << std::hex
                            << static_cast<unsigned long long>(sharp.base_address) << std::dec
                            << "\", \"stride\": " << static_cast<unsigned>(sharp.GetStride())
                            << ", \"records\": " << static_cast<unsigned>(sharp.num_records)
                            << ", \"data_format\": " << static_cast<unsigned>(sharp.data_format)
                            << ", \"number_format\": " << static_cast<unsigned>(sharp.num_format)
                            << ", \"shader_binding\": " << i
                            << "}"
                            << (i + 1 == guest_resources.size() ? "\n" : ",\n");
        }
        resource_report << "  ]\n}\n";
        const std::string report = resource_report.str();
        WriteFile(out_dir + "/resource_validation.json", report.data(), report.size());

        if (!CaptureInputs::kVsBufferResources.empty() && !resource_dependencies_match) {
            std::fprintf(stderr,
                         "[probe] VS resource dependency mismatch: recompiler=%zu capture=%zu matched=%zu\n",
                         guest_resource_count, CaptureInputs::kVsBufferResources.size(),
                         matched_resource_count);
            return false;
        } else if (resource_dependencies_match) {
            std::printf("[probe] VS guest resource descriptors and captured byte ranges match\n");
        } else {
            std::fprintf(stderr, "[probe] VS resources were not present in capture manifest\n");
        }
    }

    Shader::Backend::Bindings binding{};
    const std::vector<u32> spirv =
        Shader::Backend::SPIRV::EmitSPIRV(profile, runtime_info, program, binding);
    const std::string spv_path = out_dir + "/" + name + ".spv";
    WriteFile(spv_path, spirv.data(), spirv.size() * sizeof(u32));
    std::printf("[probe] %s: SPIR-V %zu words -> %s\n", name, spirv.size(), spv_path.c_str());

    spirv_cross::CompilerMSL msl{spirv};
    spirv_cross::CompilerMSL::Options options;
    options.set_msl_version(2, 3);
    options.platform = spirv_cross::CompilerMSL::Options::macOS;
    msl.set_msl_options(options);
    const std::string metal = msl.compile();
    const std::string metal_path = out_dir + "/" + name + ".metal";
    WriteFile(metal_path, metal.data(), metal.size());
    std::printf("[probe] %s: MSL %zu bytes -> %s\n", name, metal.size(), metal_path.c_str());
    return true;
}

} // namespace

int main(int argc, char** argv) {
    if (argc != 3) {
        std::fprintf(stderr, "usage: %s <capture-dir> <out-dir>\n", argv[0]);
        return 2;
    }
    const std::string capture = argv[1];
    const std::string out_dir = argv[2];

    std::vector<u8> vs_code = ReadFile(capture + "/draw_largest_vs.bin");
    std::vector<u8> ps_code = ReadFile(capture + "/draw_largest_ps.bin");
    g_regions.push_back({CaptureInputs::kVsCodeAddr, vs_code});
    g_regions.push_back({CaptureInputs::kPsCodeAddr, ps_code});
    g_regions.push_back({CaptureInputs::kFetchAddr, ReadFile(capture + "/draw_largest_fetch.bin")});
    g_regions.push_back({CaptureInputs::kDescriptorAddr,
                         ReadFile(capture + "/draw_largest_vertex_descriptors.bin")});

    if (!Translate("vs", Shader::HwStage::Vertex, Shader::SwStage::Vertex, vs_code,
                   CaptureInputs::kVsUserData, out_dir) ||
        !Translate("ps", Shader::HwStage::Fragment, Shader::SwStage::Fragment, ps_code,
                   CaptureInputs::kPsUserData, out_dir)) {
        return 1;
    }
    return 0;
}
