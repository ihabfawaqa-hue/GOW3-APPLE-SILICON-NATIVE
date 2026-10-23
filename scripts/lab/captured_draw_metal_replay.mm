#import <Foundation/Foundation.h>
#import <Metal/Metal.h>

#include <algorithm>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <fstream>
#include <limits>
#include <string>
#include <vector>

namespace {

id ReadJson(NSString *path, NSError **error) {
    NSData *data = [NSData dataWithContentsOfFile:path options:0 error:error];
    if (data == nil) return nil;
    return [NSJSONSerialization JSONObjectWithData:data options:NSJSONReadingFragmentsAllowed error:error];
}

bool ReadBytes(NSString *path, std::vector<uint8_t> *bytes) {
    NSData *data = [NSData dataWithContentsOfFile:path];
    if (data == nil || data.length == 0) return false;
    const auto *begin = static_cast<const uint8_t *>(data.bytes);
    bytes->assign(begin, begin + data.length);
    return true;
}

NSString *Join(NSString *directory, NSString *name) {
    return [directory stringByAppendingPathComponent:name];
}

uint64_t Number(NSDictionary *dictionary, NSString *key, uint64_t fallback = 0) {
    id value = dictionary[key];
    return [value respondsToSelector:@selector(unsignedLongLongValue)]
        ? [value unsignedLongLongValue] : fallback;
}

double Real(NSDictionary *dictionary, NSString *key, double fallback = 0.0) {
    id value = dictionary[key];
    return [value respondsToSelector:@selector(doubleValue)] ? [value doubleValue] : fallback;
}

id<MTLBuffer> NewBuffer(id<MTLDevice> device, const std::vector<uint8_t> &bytes, NSString *label) {
    id<MTLBuffer> buffer = [device newBufferWithBytes:bytes.data()
                                               length:bytes.size()
                                              options:MTLResourceStorageModeShared];
    buffer.label = label;
    return buffer;
}

id<MTLLibrary> CompileLibrary(id<MTLDevice> device, NSString *path, NSError **error) {
    NSString *source = [NSString stringWithContentsOfFile:path
                                                 encoding:NSUTF8StringEncoding
                                                    error:error];
    if (source == nil) return nil;
    MTLCompileOptions *options = [MTLCompileOptions new];
    options.languageVersion = MTLLanguageVersion2_3;
    return [device newLibraryWithSource:source options:options error:error];
}

uint64_t HexNumber(id value, uint64_t fallback = 0) {
    if (![value respondsToSelector:@selector(description)]) return fallback;
    const char *text = [[value description] UTF8String];
    if (!text || !text[0]) return fallback;
    char *end = nullptr;
    const unsigned long long parsed = strtoull(text, &end, 0);
    return end != text && *end == '\0' ? static_cast<uint64_t>(parsed) : fallback;
}

MTLVertexFormat GcnVertexFormat(uint64_t dataFormat, uint64_t numberFormat,
                               uint64_t inputClass) {
    const bool isInt = inputClass != 0;
    const bool isSigned = inputClass == 2 || numberFormat == 1 || numberFormat == 3 ||
                          numberFormat == 5 || numberFormat == 6;
    const bool normalized = !isInt &&
        (numberFormat == 0 || numberFormat == 1 || numberFormat == 6);
    if (dataFormat == 1 || dataFormat == 3 || dataFormat == 10) {
        const NSUInteger count = dataFormat == 1 ? 1 : (dataFormat == 3 ? 2 : 4);
        if (numberFormat == 7 && !isInt) return MTLVertexFormatInvalid;
        if (normalized) {
            if (isSigned) return count == 1 ? MTLVertexFormatCharNormalized
                : count == 2 ? MTLVertexFormatChar2Normalized : MTLVertexFormatChar4Normalized;
            return count == 1 ? MTLVertexFormatUCharNormalized
                : count == 2 ? MTLVertexFormatUChar2Normalized : MTLVertexFormatUChar4Normalized;
        }
        if (isSigned) return count == 1 ? MTLVertexFormatChar
            : count == 2 ? MTLVertexFormatChar2 : MTLVertexFormatChar4;
        return count == 1 ? MTLVertexFormatUChar
            : count == 2 ? MTLVertexFormatUChar2 : MTLVertexFormatUChar4;
    }
    if (dataFormat == 2 || dataFormat == 5 || dataFormat == 12) {
        const NSUInteger count = dataFormat == 2 ? 1 : (dataFormat == 5 ? 2 : 4);
        if (numberFormat == 7 && !isInt) return count == 1 ? MTLVertexFormatHalf
            : count == 2 ? MTLVertexFormatHalf2 : MTLVertexFormatHalf4;
        if (normalized) {
            if (isSigned) return count == 1 ? MTLVertexFormatShortNormalized
                : count == 2 ? MTLVertexFormatShort2Normalized : MTLVertexFormatShort4Normalized;
            return count == 1 ? MTLVertexFormatUShortNormalized
                : count == 2 ? MTLVertexFormatUShort2Normalized : MTLVertexFormatUShort4Normalized;
        }
        if (isSigned) return count == 1 ? MTLVertexFormatShort
            : count == 2 ? MTLVertexFormatShort2 : MTLVertexFormatShort4;
        return count == 1 ? MTLVertexFormatUShort
            : count == 2 ? MTLVertexFormatUShort2 : MTLVertexFormatUShort4;
    }
    if (dataFormat == 4 || dataFormat == 11 || dataFormat == 13 || dataFormat == 14) {
        const NSUInteger count = dataFormat == 4 ? 1 : (dataFormat == 11 ? 2 :
                                   (dataFormat == 13 ? 3 : 4));
        if (inputClass == 1) return count == 1 ? MTLVertexFormatUInt
            : count == 2 ? MTLVertexFormatUInt2 : count == 3 ? MTLVertexFormatUInt3 : MTLVertexFormatUInt4;
        if (inputClass == 2) return count == 1 ? MTLVertexFormatInt
            : count == 2 ? MTLVertexFormatInt2 : count == 3 ? MTLVertexFormatInt3 : MTLVertexFormatInt4;
        return count == 1 ? MTLVertexFormatFloat
            : count == 2 ? MTLVertexFormatFloat2 : count == 3 ? MTLVertexFormatFloat3 : MTLVertexFormatFloat4;
    }
    return MTLVertexFormatInvalid;
}

int Fail(NSString *stage, NSError *error) {
    fprintf(stderr, "captured-draw-replay: %s: %s\n", stage.UTF8String,
            error.localizedDescription.UTF8String ?: "unknown error");
    return 1;
}

} // namespace

int main(int argc, const char *argv[]) {
    @autoreleasepool {
        if (argc != 4) {
            fprintf(stderr, "usage: captured_draw_metal_replay <capture-dir> <shader-dir> <output-dir>\n");
            return 2;
        }
        NSString *captureDir = [NSString stringWithUTF8String:argv[1]];
        NSString *shaderDir = [NSString stringWithUTF8String:argv[2]];
        NSString *outputDir = [NSString stringWithUTF8String:argv[3]];
        NSFileManager *files = [NSFileManager defaultManager];
        NSError *error = nil;
        if (![files createDirectoryAtPath:outputDir withIntermediateDirectories:YES attributes:nil error:&error]) {
            return Fail(@"create output directory", error);
        }

        NSDictionary *drawRoot = ReadJson(Join(captureDir, @"draw_largest.json"), &error);
        if (![drawRoot isKindOfClass:[NSDictionary class]]) return Fail(@"read draw manifest", error);
        NSDictionary *inputsRoot = ReadJson(Join(captureDir, @"draw_largest_inputs.json"), &error);
        if (![inputsRoot isKindOfClass:[NSDictionary class]]) return Fail(@"read captured shader inputs", error);
        NSDictionary *draw = drawRoot[@"draw"];
        NSDictionary *viewport = drawRoot[@"viewport"];
        NSDictionary *scissor = drawRoot[@"scissor"];
        NSDictionary *vertexInputRoot = inputsRoot[@"resolved_vertex_inputs"];
        NSArray *capturedVertexInputs = vertexInputRoot[@"inputs"];
        NSArray *capturedShaderBuffers = inputsRoot[@"resolved_buffers"];
        if (![draw isKindOfClass:[NSDictionary class]] ||
            ![viewport isKindOfClass:[NSDictionary class]] ||
            ![scissor isKindOfClass:[NSDictionary class]] ||
            ![vertexInputRoot[@"status"] isEqual:@"CAPTURED"] ||
            ![capturedVertexInputs isKindOfClass:[NSArray class]] || capturedVertexInputs.count == 0 ||
            capturedVertexInputs.count > 8 ||
            ![capturedShaderBuffers isKindOfClass:[NSArray class]]) {
            fprintf(stderr, "captured-draw-replay: capture lacks complete translated V# inputs or draw state\n");
            return 1;
        }
        if (Number(inputsRoot, @"capture_update", UINT64_MAX) !=
            Number(drawRoot, @"capture_update", UINT64_MAX)) {
            fprintf(stderr, "captured-draw-replay: shader-input sidecar belongs to another draw update\n");
            return 1;
        }
        NSDictionary *resourceReport = ReadJson(Join(captureDir, @"resource-validation.json"), &error);
        if (![resourceReport isKindOfClass:[NSDictionary class]] ||
            ![resourceReport[@"status"] isEqual:@"PASS"]) {
            fprintf(stderr, "captured-draw-replay: pinned recompiler resource report is not PASS\n");
            return 1;
        }

        struct InputInfo {
            uint64_t location;
            uint64_t dataFormat;
            uint64_t numberFormat;
            uint64_t stride;
            uint64_t base;
            uint64_t records;
            uint64_t inputClass;
            bool perInstance;
            std::vector<uint8_t> bytes;
        };
        std::vector<InputInfo> vertexInputs;
        bool locations[8] = {};
        for (id value in capturedVertexInputs) {
            if (![value isKindOfClass:[NSDictionary class]]) continue;
            NSDictionary *item = value;
            const uint64_t location = Number(item, @"location", UINT64_MAX);
            const uint64_t base = HexNumber(item[@"base"], UINT64_MAX);
            const uint64_t stride = Number(item, @"stride");
            const uint64_t records = Number(item, @"num_records");
            const uint64_t requested = Number(item, @"requested_bytes");
            const uint64_t saved = Number(item, @"saved_bytes");
            NSString *filename = item[@"file"];
            if (location >= 8 || locations[location] || base < 0x10000 || stride == 0 ||
                records == 0 || records > UINT64_MAX / stride || requested != stride * records ||
                saved != requested || ![item[@"complete"] boolValue] ||
                ![filename isKindOfClass:[NSString class]] ||
                ![[filename lastPathComponent] isEqualToString:filename]) {
                fprintf(stderr, "captured-draw-replay: incomplete or unsafe resolved vertex input\n");
                return 1;
            }
            InputInfo input{location, Number(item, @"data_format"), Number(item, @"num_format"),
                            stride, base, records, Number(item, @"input_class"),
                            [item[@"per_instance"] boolValue], {}};
            if (!ReadBytes(Join(captureDir, filename), &input.bytes) || input.bytes.size() != saved) {
                fprintf(stderr, "captured-draw-replay: resolved vertex input bytes do not match the sidecar\n");
                return 1;
            }
            locations[location] = true;
            vertexInputs.push_back(std::move(input));
        }
        std::sort(vertexInputs.begin(), vertexInputs.end(),
                  [](const InputInfo &left, const InputInfo &right) { return left.location < right.location; });
        if (vertexInputs.size() != capturedVertexInputs.count) {
            fprintf(stderr, "captured-draw-replay: sidecar contains a non-object vertex input\n");
            return 1;
        }

        std::vector<uint8_t> indexBytes;
        std::vector<uint8_t> vsBytes, psBytes;
        if (!ReadBytes(Join(captureDir, @"draw_largest_index.bin"), &indexBytes) ||
            !ReadBytes(Join(shaderDir, @"vs.metal"), &vsBytes) ||
            !ReadBytes(Join(shaderDir, @"ps.metal"), &psBytes)) {
            fprintf(stderr, "captured-draw-replay: missing or empty vertex, index, or MSL input\n");
            return 1;
        }

        id<MTLDevice> device = MTLCreateSystemDefaultDevice();
        if (device == nil) {
            fprintf(stderr, "captured-draw-replay: no Metal device\n");
            return 1;
        }
        id<MTLBuffer> shaderBuffers[32] = {};
        NSMutableArray *shaderBindingReport = [NSMutableArray array];
        NSArray *recompilerResources = resourceReport[@"recompiler_resources"];
        for (id value in capturedShaderBuffers) {
            if (![value isKindOfClass:[NSDictionary class]]) continue;
            NSDictionary *item = value;
            const uint64_t infoIndex = Number(item, @"info_index", UINT64_MAX);
            const uint64_t mslIndex = Number(item, @"msl_index", UINT64_MAX);
            const uint64_t guestAddress = HexNumber(item[@"guest_address"], UINT64_MAX);
            const uint64_t requested = Number(item, @"requested_bytes");
            const uint64_t saved = Number(item, @"saved_bytes");
            NSString *filename = item[@"file"];
            NSDictionary *matched = nil;
            for (id candidate in recompilerResources) {
                if ([candidate isKindOfClass:[NSDictionary class]] &&
                    Number(candidate, @"info_index", UINT64_MAX) == infoIndex) {
                    matched = candidate;
                    break;
                }
            }
            if (mslIndex >= 32 || shaderBuffers[mslIndex] != nil ||
                ![item[@"guest_memory"] boolValue] || guestAddress < 0x10000 ||
                requested == 0 || saved != requested ||
                ![filename isKindOfClass:[NSString class]] ||
                ![[filename lastPathComponent] isEqualToString:filename] || matched == nil ||
                Number(matched, @"shader_binding", UINT64_MAX) != mslIndex ||
                HexNumber(matched[@"guest_address"], UINT64_MAX) != guestAddress ||
                ![matched[@"resolved_capture_complete"] boolValue] ||
                ![matched[@"resolved_capture_matches"] boolValue]) {
                fprintf(stderr, "captured-draw-replay: unresolved, mismatched, or unsupported VS resource binding\n");
                return 1;
            }
            std::vector<uint8_t> bytes;
            if (!ReadBytes(Join(captureDir, filename), &bytes) || bytes.size() != saved) {
                fprintf(stderr, "captured-draw-replay: resolved VS resource byte count mismatch\n");
                return 1;
            }
            shaderBuffers[mslIndex] = NewBuffer(device, bytes,
                [NSString stringWithFormat:@"captured VS guest buffer MSL %llu",
                 static_cast<unsigned long long>(mslIndex)]);
            if (shaderBuffers[mslIndex] == nil) {
                fprintf(stderr, "captured-draw-replay: Metal allocation failed for VS resource\n");
                return 1;
            }
            [shaderBindingReport addObject:@{@"msl_index": @(mslIndex),
                                             @"info_index": @(infoIndex),
                                             @"guest_address": item[@"guest_address"],
                                             @"bytes": @(saved)}];
        }
        if (shaderBindingReport.count != Number(resourceReport, @"recompiler_guest_resource_count")) {
            fprintf(stderr, "captured-draw-replay: not all recompiler guest resources were bound\n");
            return 1;
        }

        const uint64_t indexCount = Number(draw, @"index_count");
        const uint64_t indexBytesRequired = Number(draw, @"index_bytes");
        const uint64_t width = static_cast<uint64_t>(Real(viewport, @"width"));
        const uint64_t height = static_cast<uint64_t>(Real(viewport, @"height"));
        if (indexCount == 0 || indexCount > UINT32_MAX || indexBytesRequired != indexCount * 2 ||
            indexBytes.size() < indexBytesRequired ||
            width == 0 || height == 0 || width > 4096 || height > 4096 ||
            Number(draw, @"index_type") != 0) {
            fprintf(stderr, "captured-draw-replay: draw ranges or supported input formats are invalid\n");
            return 1;
        }
        NSDictionary *geometry = ReadJson(Join(outputDir, @"geometry-inputs.json"), &error);
        NSDictionary *geometryDraw = [geometry isKindOfClass:[NSDictionary class]] ? geometry[@"draw"] : nil;
        if (![geometryDraw isKindOfClass:[NSDictionary class]]) {
            fprintf(stderr, "captured-draw-replay: geometry audit does not contain a decoded base vertex\n");
            return 1;
        }
        const int64_t baseVertex = static_cast<int64_t>([geometryDraw[@"base_vertex"] longLongValue]);
        for (uint64_t index = 0; index < indexCount; ++index) {
            uint16_t capturedIndex = 0;
            std::memcpy(&capturedIndex, indexBytes.data() + index * sizeof(capturedIndex), sizeof(capturedIndex));
            const int64_t effectiveIndex = static_cast<int64_t>(capturedIndex) + baseVertex;
            if (effectiveIndex < 0) {
                fprintf(stderr, "captured-draw-replay: base vertex produces a negative V# index\n");
                return 1;
            }
            for (const auto &input : vertexInputs) {
                if (!input.perInstance && static_cast<uint64_t>(effectiveIndex) >= input.records) {
                    fprintf(stderr, "captured-draw-replay: index %lld exceeds captured V# location %llu (%llu records)\n",
                            static_cast<long long>(effectiveIndex),
                            static_cast<unsigned long long>(input.location),
                            static_cast<unsigned long long>(input.records));
                    return 1;
                }
            }
        }

        MTLScissorRect metalScissor = {
            static_cast<NSUInteger>(Number(scissor, @"x")),
            static_cast<NSUInteger>(Number(scissor, @"y")),
            static_cast<NSUInteger>(Number(scissor, @"width")),
            static_cast<NSUInteger>(Number(scissor, @"height")),
        };
        if (metalScissor.width == 0 || metalScissor.height == 0 ||
            metalScissor.x > width || metalScissor.y > height ||
            metalScissor.width > width - metalScissor.x ||
            metalScissor.height > height - metalScissor.y) {
            fprintf(stderr, "captured-draw-replay: scissor is outside the captured target\n");
            return 1;
        }

        NSError *vsError = nil;
        NSError *psError = nil;
        id<MTLLibrary> vsLibrary = CompileLibrary(device, Join(shaderDir, @"vs.metal"), &vsError);
        id<MTLLibrary> psLibrary = CompileLibrary(device, Join(shaderDir, @"ps.metal"), &psError);
        if (vsLibrary == nil) return Fail(@"compile vertex shader", vsError);
        if (psLibrary == nil) return Fail(@"compile fragment shader", psError);
        id<MTLFunction> vsFunction = [vsLibrary newFunctionWithName:@"main0"];
        id<MTLFunction> psFunction = [psLibrary newFunctionWithName:@"main0"];
        if (vsFunction == nil || psFunction == nil) {
            fprintf(stderr, "captured-draw-replay: translated MSL does not export main0 in both stages\n");
            return 1;
        }

        MTLVertexDescriptor *vertexDescriptor = [MTLVertexDescriptor vertexDescriptor];
        id<MTLBuffer> vertexInputBuffers[8] = {};
        NSMutableArray *vertexInputReport = [NSMutableArray array];
        for (const auto &input : vertexInputs) {
            const MTLVertexFormat format = GcnVertexFormat(input.dataFormat,
                                                           input.numberFormat,
                                                           input.inputClass);
            if (format == MTLVertexFormatInvalid) {
                fprintf(stderr, "captured-draw-replay: unsupported captured V# format at location %llu (dfmt=%llu nfmt=%llu class=%llu)\n",
                        static_cast<unsigned long long>(input.location),
                        static_cast<unsigned long long>(input.dataFormat),
                        static_cast<unsigned long long>(input.numberFormat),
                        static_cast<unsigned long long>(input.inputClass));
                return 1;
            }
            const NSUInteger location = static_cast<NSUInteger>(input.location);
            const NSUInteger layout = 16 + location;
            vertexDescriptor.attributes[location].format = format;
            vertexDescriptor.attributes[location].offset = 0;
            vertexDescriptor.attributes[location].bufferIndex = layout;
            vertexDescriptor.layouts[layout].stride = static_cast<NSUInteger>(input.stride);
            vertexDescriptor.layouts[layout].stepFunction = input.perInstance
                ? MTLVertexStepFunctionPerInstance : MTLVertexStepFunctionPerVertex;
            vertexDescriptor.layouts[layout].stepRate = 1;
            vertexInputBuffers[location] = NewBuffer(device, input.bytes,
                [NSString stringWithFormat:@"captured V# input location %llu",
                 static_cast<unsigned long long>(input.location)]);
            if (vertexInputBuffers[location] == nil) {
                fprintf(stderr, "captured-draw-replay: Metal allocation failed for resolved V# input\n");
                return 1;
            }
            [vertexInputReport addObject:@{@"location": @(input.location),
                                           @"guest_address": [NSString stringWithFormat:@"0x%llx",
                                               static_cast<unsigned long long>(input.base)],
                                           @"data_format": @(input.dataFormat),
                                           @"number_format": @(input.numberFormat),
                                           @"input_class": @(input.inputClass),
                                           @"stride": @(input.stride),
                                           @"records": @(input.records),
                                           @"bytes": @(input.bytes.size())}];
        }

        MTLRenderPipelineDescriptor *pipelineDescriptor = [MTLRenderPipelineDescriptor new];
        pipelineDescriptor.label = @"GoW3 captured draw diagnostic replay";
        pipelineDescriptor.vertexFunction = vsFunction;
        pipelineDescriptor.fragmentFunction = psFunction;
        pipelineDescriptor.vertexDescriptor = vertexDescriptor;
        pipelineDescriptor.colorAttachments[0].pixelFormat = MTLPixelFormatRGBA8Unorm;
        id<MTLRenderPipelineState> pipeline = [device newRenderPipelineStateWithDescriptor:pipelineDescriptor error:&error];
        if (pipeline == nil) return Fail(@"create diagnostic pipeline", error);

        MTLTextureDescriptor *textureDescriptor = [MTLTextureDescriptor texture2DDescriptorWithPixelFormat:MTLPixelFormatRGBA8Unorm
                                                                                                       width:static_cast<NSUInteger>(width)
                                                                                                      height:static_cast<NSUInteger>(height)
                                                                                                   mipmapped:NO];
        textureDescriptor.storageMode = MTLStorageModeShared;
        textureDescriptor.usage = MTLTextureUsageRenderTarget;
        id<MTLTexture> target = [device newTextureWithDescriptor:textureDescriptor];
        target.label = @"GoW3 captured draw diagnostic target";
        id<MTLBuffer> indexBuffer = NewBuffer(device, indexBytes, @"captured Index16 stream");
        if (target == nil || indexBuffer == nil) {
            fprintf(stderr, "captured-draw-replay: Metal allocation failed\n");
            return 1;
        }

        MTLRenderPassDescriptor *pass = [MTLRenderPassDescriptor renderPassDescriptor];
        pass.colorAttachments[0].texture = target;
        pass.colorAttachments[0].loadAction = MTLLoadActionClear;
        pass.colorAttachments[0].storeAction = MTLStoreActionStore;
        pass.colorAttachments[0].clearColor = MTLClearColorMake(0.0, 0.0, 0.0, 1.0);
        id<MTLCommandQueue> queue = [device newCommandQueue];
        id<MTLCommandBuffer> command = [queue commandBuffer];
        command.label = @"GoW3 captured draw diagnostic command";
        id<MTLRenderCommandEncoder> encoder = [command renderCommandEncoderWithDescriptor:pass];
        [encoder setRenderPipelineState:pipeline];
        for (NSUInteger index = 0; index < 32; ++index) {
            if (shaderBuffers[index] != nil) [encoder setVertexBuffer:shaderBuffers[index] offset:0 atIndex:index];
        }
        for (NSUInteger location = 0; location < 8; ++location) {
            if (vertexInputBuffers[location] != nil) {
                [encoder setVertexBuffer:vertexInputBuffers[location] offset:0 atIndex:16 + location];
            }
        }
        MTLViewport metalViewport = {
            Real(viewport, @"x"), Real(viewport, @"y"), Real(viewport, @"width"), Real(viewport, @"height"),
            Real(viewport, @"znear"), Real(viewport, @"zfar", 1.0),
        };
        [encoder setViewport:metalViewport];
        [encoder setScissorRect:metalScissor];
        [encoder setTriangleFillMode:MTLTriangleFillModeFill];
        [encoder setCullMode:MTLCullModeNone];
        [encoder setFrontFacingWinding:MTLWindingCounterClockwise];
        [encoder drawIndexedPrimitives:MTLPrimitiveTypeTriangle
                            indexCount:static_cast<NSUInteger>(indexCount)
                             indexType:MTLIndexTypeUInt16
                           indexBuffer:indexBuffer
                     indexBufferOffset:0
                        instanceCount:1
                           baseVertex:static_cast<NSInteger>(baseVertex)
                         baseInstance:0];
        [encoder endEncoding];
        [command commit];
        [command waitUntilCompleted];
        if (command.status != MTLCommandBufferStatusCompleted) {
            return Fail(@"execute diagnostic draw", command.error);
        }

        const size_t bytesPerRow = static_cast<size_t>(width) * 4;
        std::vector<uint8_t> pixels(bytesPerRow * static_cast<size_t>(height));
        [target getBytes:pixels.data()
             bytesPerRow:bytesPerRow
              fromRegion:MTLRegionMake2D(0, 0, static_cast<NSUInteger>(width), static_cast<NSUInteger>(height))
             mipmapLevel:0];
        std::ofstream raw(std::string(Join(outputDir, @"captured_draw.rgba").UTF8String), std::ios::binary);
        raw.write(reinterpret_cast<const char *>(pixels.data()), static_cast<std::streamsize>(pixels.size()));
        raw.close();
        if (!raw) {
            fprintf(stderr, "captured-draw-replay: failed to save texture readback\n");
            return 1;
        }

        uint64_t nonclear = 0;
        NSUInteger minX = static_cast<NSUInteger>(width), minY = static_cast<NSUInteger>(height), maxX = 0, maxY = 0;
        for (NSUInteger y = 0; y < height; ++y) {
            for (NSUInteger x = 0; x < width; ++x) {
                const size_t offset = static_cast<size_t>(y) * bytesPerRow + static_cast<size_t>(x) * 4;
                if (pixels[offset] > 8 || pixels[offset + 1] > 8 || pixels[offset + 2] > 8) {
                    ++nonclear;
                    minX = std::min(minX, x); minY = std::min(minY, y);
                    maxX = std::max(maxX, x); maxY = std::max(maxY, y);
                }
            }
        }

        NSDictionary *result = @{
            @"status": @"EXECUTED",
            @"scope": @"single captured indexed draw; translated VS/PS, all captured resolved V# inputs, guest VS buffers, indices, viewport and scissor",
            @"limitations": @[@"no guest depth/stencil attachment", @"no guest blend state", @"no texture bindings or multipass composition", @"diagnostic Metal replay, not the production renderer"],
            @"device": device.name ?: @"unknown",
            @"width": @(width), @"height": @(height),
            @"index_count": @(indexCount), @"base_vertex": @(baseVertex),
            @"vertex_input_bindings": vertexInputReport,
            @"shader_buffer_bindings": shaderBindingReport,
            @"nonclear_pixel_count": @(nonclear),
            @"nonclear_bounds": nonclear ? @{@"min_x": @(minX), @"min_y": @(minY), @"max_x": @(maxX), @"max_y": @(maxY)} : @{},
        };
        NSData *json = [NSJSONSerialization dataWithJSONObject:result options:NSJSONWritingPrettyPrinted error:&error];
        if (json == nil || ![json writeToFile:Join(outputDir, @"replay.json") options:NSDataWritingAtomic error:&error]) {
            return Fail(@"write result JSON", error);
        }
        printf("captured-draw-replay: %s, device=%s, nonclear_pixels=%llu/%llu\n",
               command.status == MTLCommandBufferStatusCompleted ? "executed" : "failed",
               device.name.UTF8String, static_cast<unsigned long long>(nonclear),
               static_cast<unsigned long long>(width * height));
        return 0;
    }
}
