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

NSDictionary *ResourceForBinding(NSDictionary *report, uint64_t binding) {
    NSArray *resources = report[@"resources"];
    for (id value in resources) {
        if (![value isKindOfClass:[NSDictionary class]]) continue;
        NSDictionary *resource = value;
        if (Number(resource, @"shader_binding", UINT64_MAX) == binding) return resource;
    }
    return nil;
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
        NSDictionary *draw = drawRoot[@"draw"];
        NSDictionary *vertex = drawRoot[@"vertex_buffer"];
        NSDictionary *viewport = drawRoot[@"viewport"];
        NSDictionary *scissor = drawRoot[@"scissor"];
        NSArray *attributes = drawRoot[@"fetch_attributes"];
        if (![draw isKindOfClass:[NSDictionary class]] ||
            ![vertex isKindOfClass:[NSDictionary class]] ||
            ![viewport isKindOfClass:[NSDictionary class]] ||
            ![scissor isKindOfClass:[NSDictionary class]] || attributes.count != 3) {
            fprintf(stderr, "captured-draw-replay: capture lacks draw, vertex, viewport, or scissor state\n");
            return 1;
        }
        const uint64_t vertexAddress = strtoull([vertex[@"address"] description].UTF8String, nullptr, 0);
        const uint64_t expectedOffsets[] = {0, 28, 32};
        const uint64_t expectedFormats[] = {13, 10, 12};
        const uint64_t expectedNumbers[] = {7, 0, 5};
        for (NSUInteger index = 0; index < 3; ++index) {
            NSDictionary *attribute = attributes[index];
            const uint64_t address = strtoull([attribute[@"address"] description].UTF8String, nullptr, 0);
            if (Number(attribute, @"index", UINT64_MAX) != index ||
                address != vertexAddress + expectedOffsets[index] ||
                Number(attribute, @"stride") != 40 ||
                Number(attribute, @"data_format") != expectedFormats[index] ||
                Number(attribute, @"number_format") != expectedNumbers[index]) {
                fprintf(stderr, "captured-draw-replay: unsupported or inconsistent vertex attribute %lu\n",
                        static_cast<unsigned long>(index));
                return 1;
            }
        }
        NSDictionary *resourceReport = ReadJson(Join(captureDir, @"resource-validation.json"), &error);
        if (![resourceReport isKindOfClass:[NSDictionary class]] ||
            ![resourceReport[@"status"] isEqual:@"PASS"]) {
            fprintf(stderr, "captured-draw-replay: pinned recompiler resource report is not PASS\n");
            return 1;
        }

        std::vector<uint8_t> vertexBytes, indexBytes, resource0Bytes, resource1Bytes;
        std::vector<uint8_t> vsBytes, psBytes;
        if (!ReadBytes(Join(captureDir, @"draw_largest_vertex.bin"), &vertexBytes) ||
            !ReadBytes(Join(captureDir, @"draw_largest_index.bin"), &indexBytes) ||
            !ReadBytes(Join(shaderDir, @"vs.metal"), &vsBytes) ||
            !ReadBytes(Join(shaderDir, @"ps.metal"), &psBytes)) {
            fprintf(stderr, "captured-draw-replay: missing or empty vertex, index, or MSL input\n");
            return 1;
        }
        NSDictionary *resource0 = ResourceForBinding(resourceReport, 0);
        NSDictionary *resource1 = ResourceForBinding(resourceReport, 1);
        if (resource0 == nil || resource1 == nil ||
            ![[resource0 objectForKey:@"complete"] boolValue] ||
            ![[resource1 objectForKey:@"complete"] boolValue]) {
            fprintf(stderr, "captured-draw-replay: expected two complete shader buffers at bindings 0 and 1\n");
            return 1;
        }
        NSString *resource0File = [NSString stringWithFormat:@"draw_largest_vs_buffer_slot%llu.bin",
                                   static_cast<unsigned long long>(Number(resource0, @"slot"))];
        NSString *resource1File = [NSString stringWithFormat:@"draw_largest_vs_buffer_slot%llu.bin",
                                   static_cast<unsigned long long>(Number(resource1, @"slot"))];
        if (!ReadBytes(Join(captureDir, resource0File), &resource0Bytes) ||
            !ReadBytes(Join(captureDir, resource1File), &resource1Bytes) ||
            resource0Bytes.size() != Number(resource0, @"saved_bytes") ||
            resource1Bytes.size() != Number(resource1, @"saved_bytes")) {
            fprintf(stderr, "captured-draw-replay: shader buffer byte count disagrees with its validation report\n");
            return 1;
        }

        const uint64_t indexCount = Number(draw, @"index_count");
        const uint64_t indexBytesRequired = Number(draw, @"index_bytes");
        const uint64_t stride = Number(vertex, @"stride");
        const uint64_t records = Number(vertex, @"records");
        const uint64_t width = static_cast<uint64_t>(Real(viewport, @"width"));
        const uint64_t height = static_cast<uint64_t>(Real(viewport, @"height"));
        if (indexCount == 0 || indexCount > UINT32_MAX || indexBytesRequired != indexCount * 2 ||
            indexBytes.size() < indexBytesRequired || stride != 40 || records * stride > vertexBytes.size() ||
            width == 0 || height == 0 || width > 4096 || height > 4096 ||
            Number(draw, @"index_type") != 0) {
            fprintf(stderr, "captured-draw-replay: draw ranges or supported input formats are invalid\n");
            return 1;
        }

        id<MTLDevice> device = MTLCreateSystemDefaultDevice();
        if (device == nil) {
            fprintf(stderr, "captured-draw-replay: no Metal device\n");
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
        vertexDescriptor.attributes[0].format = MTLVertexFormatFloat3;
        vertexDescriptor.attributes[0].offset = 0;
        vertexDescriptor.attributes[0].bufferIndex = 2;
        vertexDescriptor.attributes[1].format = MTLVertexFormatUChar4Normalized;
        vertexDescriptor.attributes[1].offset = 28;
        vertexDescriptor.attributes[1].bufferIndex = 2;
        vertexDescriptor.attributes[2].format = MTLVertexFormatShort4;
        vertexDescriptor.attributes[2].offset = 32;
        vertexDescriptor.attributes[2].bufferIndex = 2;
        vertexDescriptor.layouts[2].stride = static_cast<NSUInteger>(stride);
        vertexDescriptor.layouts[2].stepFunction = MTLVertexStepFunctionPerVertex;
        vertexDescriptor.layouts[2].stepRate = 1;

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
        id<MTLBuffer> vertexBuffer = NewBuffer(device, vertexBytes, @"captured Liverpool vertex records");
        id<MTLBuffer> indexBuffer = NewBuffer(device, indexBytes, @"captured Index16 stream");
        id<MTLBuffer> shaderBuffer0 = NewBuffer(device, resource0Bytes, @"captured VS guest buffer binding 0");
        id<MTLBuffer> shaderBuffer1 = NewBuffer(device, resource1Bytes, @"captured VS guest buffer binding 1");
        if (target == nil || vertexBuffer == nil || indexBuffer == nil || shaderBuffer0 == nil || shaderBuffer1 == nil) {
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
        [encoder setVertexBuffer:shaderBuffer0 offset:0 atIndex:0];
        [encoder setVertexBuffer:shaderBuffer1 offset:0 atIndex:1];
        [encoder setVertexBuffer:vertexBuffer offset:0 atIndex:2];
        MTLViewport metalViewport = {
            Real(viewport, @"x"), Real(viewport, @"y"), Real(viewport, @"width"), Real(viewport, @"height"),
            Real(viewport, @"znear"), Real(viewport, @"zfar", 1.0),
        };
        [encoder setViewport:metalViewport];
        MTLScissorRect metalScissor = {
            static_cast<NSUInteger>(Number(scissor, @"x")),
            static_cast<NSUInteger>(Number(scissor, @"y")),
            std::min<NSUInteger>(static_cast<NSUInteger>(Number(scissor, @"width")), static_cast<NSUInteger>(width)),
            std::min<NSUInteger>(static_cast<NSUInteger>(Number(scissor, @"height")), static_cast<NSUInteger>(height)),
        };
        if (metalScissor.width == 0 || metalScissor.height == 0 ||
            metalScissor.x + metalScissor.width > width || metalScissor.y + metalScissor.height > height) {
            fprintf(stderr, "captured-draw-replay: scissor is outside the captured target\n");
            return 1;
        }
        [encoder setScissorRect:metalScissor];
        [encoder setTriangleFillMode:MTLTriangleFillModeFill];
        [encoder setCullMode:MTLCullModeNone];
        [encoder setFrontFacingWinding:MTLWindingCounterClockwise];
        [encoder drawIndexedPrimitives:MTLPrimitiveTypeTriangle
                            indexCount:static_cast<NSUInteger>(indexCount)
                             indexType:MTLIndexTypeUInt16
                           indexBuffer:indexBuffer
                     indexBufferOffset:0];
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
            @"scope": @"single captured indexed draw; exact translated vertex and fragment shaders; captured index, vertex and VS resource bytes",
            @"limitations": @[@"no guest depth/stencil attachment", @"no guest blend state", @"no texture sampling or multipass composition", @"constant-white fragment shader for this captured program", @"diagnostic Metal replay, not the production renderer"],
            @"device": device.name ?: @"unknown",
            @"width": @(width), @"height": @(height),
            @"index_count": @(indexCount), @"vertex_stride": @(stride), @"vertex_records": @(records),
            @"shader_buffer_bindings": @[@{@"binding": @0, @"guest_address": resource0[@"guest_address"], @"bytes": @(resource0Bytes.size())},
                                         @{@"binding": @1, @"guest_address": resource1[@"guest_address"], @"bytes": @(resource1Bytes.size())}],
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
