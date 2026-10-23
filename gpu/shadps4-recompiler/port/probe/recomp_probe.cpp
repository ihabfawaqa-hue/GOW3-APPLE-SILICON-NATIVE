// SPDX-License-Identifier: GPL-2.0-or-later
// Port probe (not upstream): translates the captured GoW3 draw's vertex and pixel shaders
// through the vendored recompiler, then SPIR-V, then SPIRV-Cross MSL.
//
// usage: recomp_probe <capture-dir> <out-dir>
//   <capture-dir> is a gpu-captures directory from a bounded run (draw_largest_*.bin).
//   <out-dir> receives vs.spv / vs.metal / ps.spv / ps.metal.

#include <array>
#include <algorithm>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <fstream>
#include <iterator>
#include <memory>
#include <optional>
#include <span>
#include <sstream>
#include <string>
#include <vector>

#include "common/types.h"
#include "common/assert.h"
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
    if (hw_stage == Shader::HwStage::Fragment && CaptureInputs::kFragmentStateCaptured) {
        const auto& captured = CaptureInputs::kFragmentState;
        auto& fs = runtime_info.hw.fs;
        std::memcpy(&fs.en_flags, &captured.input_ena, sizeof(u32));
        std::memcpy(&fs.addr_flags, &captured.input_addr, sizeof(u32));
        fs.num_inputs = static_cast<s32>(captured.input_count);
        for (u32 input = 0; input < captured.input_count; ++input) {
            AmdGpu::PsInputControl control{};
            std::memcpy(&control, &captured.input_cntl[input], sizeof(u32));
            auto& runtime_input = fs.inputs[input];
            runtime_input.param_index = static_cast<u8>(control.input_offset);
            runtime_input.is_default = control.use_default;
            runtime_input.is_flat = control.flat_shade;
            runtime_input.default_value = static_cast<u8>(control.default_value);
        }
        const auto z_format = static_cast<AmdGpu::ShaderExportFormat>(
            captured.z_export_format & 0xFu);
        const bool z_uncompressed = z_format == AmdGpu::ShaderExportFormat::R_32 ||
            z_format == AmdGpu::ShaderExportFormat::GR_32 ||
            z_format == AmdGpu::ShaderExportFormat::AR_32 ||
            z_format == AmdGpu::ShaderExportFormat::ABGR_32;
        fs.z_export_format = z_uncompressed ? z_format : AmdGpu::ShaderExportFormat::R_32;
        for (u32 target = 0; target < 8; ++target) {
            const auto export_format = static_cast<AmdGpu::ShaderExportFormat>(
                (captured.color_export_formats >> (4 * target)) & 0xFu);
            if (export_format == AmdGpu::ShaderExportFormat::Zero) continue;
            auto& mrt = fs.color_buffers[target];
            mrt.data_format = AmdGpu::DataFormat::Format8_8_8_8;
            mrt.num_format = AmdGpu::NumberFormat::Unorm;
            mrt.export_format = export_format;
            mrt.swizzle.array = {AmdGpu::CompSwizzle::Red, AmdGpu::CompSwizzle::Green,
                                 AmdGpu::CompSwizzle::Blue, AmdGpu::CompSwizzle::Alpha};
        }
    } else if (hw_stage == Shader::HwStage::Fragment) {
        // This fallback supports structural translation only; the output format is a placeholder.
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
    std::optional<Shader::IR::Program> translated_program;
    try {
        Common::Assert::ThrowOnFailure guard;
        translated_program.emplace(
            Shader::TranslateProgram(code, pools, info, runtime_info, profile));
    } catch (const std::exception& error) {
        std::fprintf(stderr, "[probe] %s translation failed with captured runtime state: %s\n",
                     name, error.what());
        return false;
    }
    auto& program = *translated_program;
    bool captured_flat_user_data = false;
    if (hw_stage == Shader::HwStage::Vertex && CaptureInputs::kVsFlatUserDataCaptured) {
        if (CaptureInputs::kVsFlatUserData.size() != info.flattened_ud_buf.size() ||
            CaptureInputs::kVsFlatUserData.size() < user_data.size() ||
            !std::equal(user_data.begin(), user_data.end(), CaptureInputs::kVsFlatUserData.begin())) {
            std::fprintf(stderr,
                         "[probe] captured flat user data does not match shader layout or VS user data "
                         "(capture=%zu recompiler=%zu)\n",
                         CaptureInputs::kVsFlatUserData.size(), info.flattened_ud_buf.size());
            return false;
        }
        std::copy(CaptureInputs::kVsFlatUserData.begin(), CaptureInputs::kVsFlatUserData.end(),
                  info.flattened_ud_buf.begin());
        captured_flat_user_data = true;
    }
    std::printf("[probe] %s: translated %zu dwords, %zu blocks, buffers=%zu images=%zu "
                "samplers=%zu uses_dma=%d readconst=0x%x fetch=%d flat_reads=%zu flat_captured=%d\n",
                name, code.size(), program.blocks.size(), info.buffers.size(),
                info.images.size(), info.samplers.size(), info.uses_dma,
                static_cast<unsigned>(info.readconst_types), info.has_fetch_shader,
                info.flat_user_data_reads.size(), captured_flat_user_data ? 1 : 0);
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
        struct ProbedResource {
            size_t info_index;
            AmdGpu::Buffer sharp;
            std::array<u32, 4> raw;
            bool descriptor_known;
            bool raw_zero;
            bool captured;
            bool capture_matches;
            bool capture_complete;
            u64 captured_bytes;
        };
        std::vector<ProbedResource> guest_resources;
        size_t raw_zero_descriptor_count = 0;
        size_t unresolved_descriptor_count = 0;
        size_t matched_resolved_buffer_count = 0;
        bool required_flat_data_missing = false;
        for (size_t info_index = 0; info_index < info.buffers.size(); ++info_index) {
            const auto& resource = info.buffers[info_index];
            if (resource.IsSpecial()) continue;
            const auto sharp = resource.GetSharp(info);
            std::array<u32, 4> raw_descriptor{};
            bool descriptor_known = true;
            u8 load_mask = resource.sharp_fetch.load_mask;
            for (u32 dword = 0; dword < raw_descriptor.size(); ++dword) {
                const auto offset = resource.sharp_fetch.offsets[dword];
                if (offset == Shader::UNKNOWN_LOCATION) {
                    descriptor_known = false;
                    break;
                }
                if (offset >= CaptureInputs::kVsUserData.size() && !captured_flat_user_data) {
                    descriptor_known = false;
                    required_flat_data_missing = true;
                    break;
                }
                if (offset >= info.flattened_ud_buf.size()) {
                    descriptor_known = false;
                    required_flat_data_missing = true;
                    break;
                }
                raw_descriptor[dword] = (load_mask & 1)
                    ? info.flattened_ud_buf[offset]
                    : resource.sharp_fetch.immediates[dword];
                load_mask >>= 1;
            }
            const bool raw_zero = descriptor_known &&
                std::all_of(raw_descriptor.begin(), raw_descriptor.end(),
                            [](u32 word) { return word == 0; }) &&
                resource.post_op == Shader::SharpFetchPostOp::None;
            if (raw_zero) {
                ++raw_zero_descriptor_count;
            } else if (!descriptor_known) {
                ++unresolved_descriptor_count;
            }

            const u64 expected_bytes = sharp.Valid()
                ? static_cast<u64>(std::max<u32>(sharp.GetStride(), 1)) * sharp.num_records
                : 0;
            const auto captured = std::find_if(
                CaptureInputs::kVsResolvedBuffers.begin(), CaptureInputs::kVsResolvedBuffers.end(),
                [info_index](const auto& item) { return item.info_index == info_index; });
            const bool has_capture = captured != CaptureInputs::kVsResolvedBuffers.end();
            const bool capture_matches = has_capture && captured->guest_memory &&
                captured->address == sharp.base_address &&
                captured->requested_bytes == expected_bytes;
            const bool capture_complete = capture_matches &&
                captured->saved_bytes == captured->requested_bytes;
            if (capture_complete) ++matched_resolved_buffer_count;

            for (const auto& captured : CaptureInputs::kVsBufferResources) {
                if (!raw_zero && captured.address == sharp.base_address &&
                    captured.stride == sharp.GetStride() &&
                    captured.records == sharp.num_records &&
                    captured.data_format == sharp.data_format &&
                    captured.number_format == sharp.num_format &&
                    captured.saved_bytes == captured.requested_bytes &&
                    !matched_slots[captured.slot]) {
                    matched_slots[captured.slot] = true;
                    shader_bindings[captured.slot] = static_cast<int>(info_index);
                    std::printf("[probe] VS guest resource at 0x%llx matches capture slot %u "
                                "(%llu/%llu bytes)\n",
                                static_cast<unsigned long long>(sharp.base_address), captured.slot,
                                static_cast<unsigned long long>(captured.saved_bytes),
                                static_cast<unsigned long long>(captured.requested_bytes));
                    break;
                }
            }
            guest_resources.push_back({info_index, sharp, raw_descriptor, descriptor_known,
                                       raw_zero, has_capture, capture_matches, capture_complete,
                                       has_capture ? captured->saved_bytes : 0});
        }

        const bool resolved_buffers_complete = CaptureInputs::kResolvedBuffersCaptured &&
            unresolved_descriptor_count == 0 &&
            matched_resolved_buffer_count == guest_resources.size();
        const char* resource_status = nullptr;
        if (required_flat_data_missing || !captured_flat_user_data &&
            !info.flat_user_data_reads.empty()) {
            resource_status = "NOT_CAPTURED_FLAT_USERDATA";
        } else if (!CaptureInputs::kResolvedBuffersCaptured) {
            resource_status = "NOT_CAPTURED_RESOLVED_BUFFERS";
        } else if (resolved_buffers_complete && raw_zero_descriptor_count > 0) {
            resource_status = "PARTIAL_NULL_DESCRIPTOR";
        } else if (resolved_buffers_complete) {
            resource_status = "PASS";
            resource_dependencies_match = true;
        } else {
            resource_status = "FAIL";
        }
        std::ostringstream resource_report;
        resource_report << "{\n  \"status\": \""
                        << resource_status
                        << "\",\n  \"capture_resource_count\": "
                        << CaptureInputs::kVsBufferResources.size()
                        << ",\n  \"recompiler_guest_resource_count\": " << guest_resources.size()
                        << ",\n  \"raw_zero_descriptor_count\": " << raw_zero_descriptor_count
                        << ",\n  \"unresolved_descriptor_count\": " << unresolved_descriptor_count
                        << ",\n  \"captured_flat_user_data\": "
                        << (captured_flat_user_data ? "true" : "false")
                        << ",\n  \"resolved_buffers_capture_available\": "
                        << (CaptureInputs::kResolvedBuffersCaptured ? "true" : "false")
                        << ",\n  \"matched_resolved_buffer_count\": " << matched_resolved_buffer_count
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
            const auto& resource = guest_resources[i];
            const auto& sharp = resource.sharp;
            const auto& raw = resource.raw;
            resource_report << "    {\"info_index\": " << resource.info_index
                            << ", \"guest_address\": \"0x" << std::hex
                            << static_cast<unsigned long long>(sharp.base_address) << std::dec
                            << "\", \"stride\": " << static_cast<unsigned>(sharp.GetStride())
                            << ", \"records\": " << static_cast<unsigned>(sharp.num_records)
                            << ", \"data_format\": " << static_cast<unsigned>(sharp.data_format)
                            << ", \"number_format\": " << static_cast<unsigned>(sharp.num_format)
                            << ", \"raw_descriptor_known\": "
                            << (resource.descriptor_known ? "true" : "false")
                            << ", \"raw_descriptor_dwords\": [\"0x" << std::hex
                            << raw[0] << "\", \"0x" << raw[1] << "\", \"0x" << raw[2]
                            << "\", \"0x" << raw[3] << std::dec << "\"]"
                            << ", \"raw_all_zero_descriptor\": "
                            << (resource.raw_zero ? "true" : "false")
                            << ", \"resolved_capture_present\": "
                            << (resource.captured ? "true" : "false")
                            << ", \"resolved_capture_matches\": "
                            << (resource.capture_matches ? "true" : "false")
                            << ", \"resolved_capture_complete\": "
                            << (resource.capture_complete ? "true" : "false")
                            << ", \"resolved_capture_saved_bytes\": " << resource.captured_bytes
                            << ", \"shader_binding\": " << resource.info_index
                            << "}"
                            << (i + 1 == guest_resources.size() ? "\n" : ",\n");
        }
        resource_report << "  ]\n}\n";
        const std::string report = resource_report.str();
        WriteFile(out_dir + "/resource_validation.json", report.data(), report.size());

        if (resource_dependencies_match) {
            std::printf("[probe] VS recompiler buffers match captured guest ranges\n");
        } else {
            std::fprintf(stderr, "[probe] VS resource status: %s; resource execution is not replay-complete\n",
                         resource_status);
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
