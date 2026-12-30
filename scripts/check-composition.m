// Run on liuqin before and after updating TurnipMetal. Exercises a padded target
// whose row pitch requires the driver's intermediate image.
#import <Foundation/Foundation.h>
#import <Metal/Metal.h>
#include <stdint.h>

static int testPitch(unsigned pitch) {
    @autoreleasepool {
        id<MTLDevice> device = MTLCreateSystemDefaultDevice();
        id<MTLCommandQueue> queue = [device newCommandQueue];
        enum { width = 517, height = 259, prefix = 16 };
        const NSUInteger words = prefix + pitch * height + 16;
        id<MTLBuffer> buffer = [device newBufferWithLength:words * 4 options:MTLResourceStorageModeShared];
        MTLTextureDescriptor *shape = [MTLTextureDescriptor texture2DDescriptorWithPixelFormat:MTLPixelFormatRGBA8Unorm
                                                                                       width:width height:height mipmapped:NO];
        shape.usage = MTLTextureUsageRenderTarget;
        shape.storageMode = MTLStorageModeShared;
        id<MTLTexture> target = [buffer newTextureWithDescriptor:shape offset:prefix * 4 bytesPerRow:pitch * 4];
        if (!target || !queue || !buffer.contents) {
            fprintf(stderr, "Test requires a renderable padded buffer texture\n");
            return 1;
        }
        NSString *source = @"#include <metal_stdlib>\nusing namespace metal;\n"
          "vertex float4 v(uint i [[vertex_id]]) { return float4(i==1?3.0:-1.0,i==2?3.0:-1.0,0,1); }"
          "fragment float4 f() { return float4(0,1,0,1); }";
        NSError *error = nil;
        id<MTLLibrary> library = [device newLibraryWithSource:source options:nil error:&error];
        if (!library) { NSLog(@"%@", error); return 2; }
        MTLRenderPipelineDescriptor *descriptor = [MTLRenderPipelineDescriptor new];
        descriptor.vertexFunction = [library newFunctionWithName:@"v"];
        descriptor.fragmentFunction = [library newFunctionWithName:@"f"];
        descriptor.colorAttachments[0].pixelFormat = shape.pixelFormat;
        id<MTLRenderPipelineState> pipeline = [device newRenderPipelineStateWithDescriptor:descriptor error:&error];
        if (!pipeline) { NSLog(@"%@", error); return 3; }
        uint32_t *pixels = buffer.contents;
        const MTLScissorRect rects[] = {{0,0,width,height}, {129,65,33,31}, {515,255,2,4}, {0,0,1,1}, {73,39,179,83}};
        for (unsigned test = 0; test < sizeof rects / sizeof rects[0]; ++test) {
            for (unsigned i = 0; i < words; ++i) pixels[i] = 0xff000000u | i;
            MTLRenderPassDescriptor *pass = [MTLRenderPassDescriptor renderPassDescriptor];
            pass.colorAttachments[0].texture = target;
            pass.colorAttachments[0].loadAction = test ? MTLLoadActionLoad : MTLLoadActionClear;
            pass.colorAttachments[0].storeAction = MTLStoreActionStore;
            pass.colorAttachments[0].clearColor = MTLClearColorMake(1,0,0,1);
            id<MTLCommandBuffer> commands = [queue commandBuffer];
            id<MTLRenderCommandEncoder> render = [commands renderCommandEncoderWithDescriptor:pass];
            MTLScissorRect rect = rects[test];
            if (test) {
                [render setRenderPipelineState:pipeline];
                if (test == 4)
                    [render setViewport:(MTLViewport){rect.x, rect.y, rect.width, rect.height, 0, 1}];
                else
                    [render setScissorRect:rect];
                [render drawPrimitives:MTLPrimitiveTypeTriangle vertexStart:0 vertexCount:3];
            }
            [render endEncoding];
            [commands commit];
            [commands waitUntilCompleted];
            if (commands.status != MTLCommandBufferStatusCompleted) { NSLog(@"%@", commands.error); return 4; }
            for (unsigned i = 0; i < words; ++i) {
                unsigned x = (i - prefix) % pitch, y = (i - prefix) / pitch;
                bool inside = x >= rect.x && x < rect.x + rect.width && y >= rect.y && y < rect.y + rect.height;
                uint32_t expected = inside ? (test ? 0xff00ff00u : 0xff0000ffu) : (0xff000000u | i);
                if (pixels[i] != expected) {
                    fprintf(stderr,"case %u offset %u got %08x expected %08x\n",test,i,pixels[i],expected);
                    return 5;
                }
            }
        }
        printf("PASS pitch=%u clear, partial, edge, single pixel, viewport, row padding and guards\n", pitch);
    }
    return 0;
}

int main(void) {
    const int status = testPitch(521);
    return status ? status : testPitch(528);  // 64-byte aligned row
}
