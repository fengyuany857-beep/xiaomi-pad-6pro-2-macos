// Standalone paired workload. Private test content only, no display surfaces.
// clang -fobjc-arc -framework Foundation -framework Metal scripts/liuqin-frame-probe.m -o /tmp/frame-probe
#import <Foundation/Foundation.h>
#import <Metal/Metal.h>
#include <time.h>
#include <unistd.h>

static double now(void) { return clock_gettime_nsec_np(CLOCK_UPTIME_RAW) * 1e-9; }

int main(int argc, char **argv) {
  @autoreleasepool {
    id<MTLDevice> d = MTLCreateSystemDefaultDevice();
    fprintf(stderr, "Metal %s\n", d.name.UTF8String);
    if (!d) return 1;
    NSString *src = @"#include <metal_stdlib>\nusing namespace metal;\n"
    "kernel void moveTile(device const uint4 *a [[buffer(0)]], device uint4 *b [[buffer(1)]],"
    "constant uint &turn [[buffer(2)]], uint2 p [[thread_position_in_grid]]) {"
    "if(p.x>=450 || p.y>=720)return;"
    "uint4 v[4]; for(uint i=0;i<4;++i) v[i]=a[turn ? (1799-4*p.x-i)*720+p.y : (4*p.y+i)*450+p.x];"
    "for(uint j=0;j<4;++j) b[(4*p.y+j)*450+p.x]=(turn?uint4(v[0][j],v[1][j],v[2][j],v[3][j]):v[j])|0xff000000u;}";
    NSError *err = nil;
    id<MTLLibrary> lib = [d newLibraryWithSource:src options:nil error:&err];
    if (!lib) { NSLog(@"%@",err); return 2; }
    id<MTLComputePipelineState> pipe = [d newComputePipelineStateWithFunction:[lib newFunctionWithName:@"moveTile"] error:&err];
    if (!pipe) { NSLog(@"%@",err); return 3; }
    id<MTLCommandQueue> q = [d newCommandQueue];
    NSUInteger bytes=2880*1800*4;
    id<MTLBuffer> a=[d newBufferWithLength:bytes options:MTLResourceStorageModeShared];
    id<MTLBuffer> b=[d newBufferWithLength:bytes options:MTLResourceStorageModeShared];
    if (!a || !b || !q) return 4;
    uint32_t *input=a.contents, *output=b.contents;
    for(unsigned i=0;i<bytes/4;i++) input[i]=i;
    puts("t_s,round,mode,commit_us,commit_to_start_us,after_commit_to_start_us,gpu_us,return_us");
    double origin=now();
    int rounds=argc>1?atoi(argv[1]):30;
    unsigned pauseUs=argc>2?atoi(argv[2]):5000;
    for(int i=-4;i<rounds;i++) for(unsigned j=0;j<3;j++) @autoreleasepool {
      unsigned mode=(j+i+6)%3;
      id<MTLCommandBuffer> cb=[q commandBuffer];
      if(mode==2) {
        id<MTLBlitCommandEncoder> enc=[cb blitCommandEncoder];
        [enc copyFromBuffer:a sourceOffset:0 toBuffer:b destinationOffset:0 size:bytes];
        [enc endEncoding];
      } else {
        id<MTLComputeCommandEncoder> enc=[cb computeCommandEncoder];
        [enc setComputePipelineState:pipe];
        [enc setBuffer:a offset:0 atIndex:0];
        [enc setBuffer:b offset:0 atIndex:1];
        [enc setBytes:&mode length:sizeof(mode) atIndex:2];
        [enc dispatchThreadgroups:MTLSizeMake(57,90,1) threadsPerThreadgroup:MTLSizeMake(8,8,1)];
        [enc endEncoding];
      }
      double start=now();
      [cb commit];
      double sent=now();
      [cb waitUntilCompleted];
      double end=now(), gs=cb.GPUStartTime, ge=cb.GPUEndTime;
      if(cb.status!=MTLCommandBufferStatusCompleted || gs<=0 || ge<=gs) { NSLog(@"%@ %f %f",cb.error,gs,ge); return 5; }
      if(i==-4) for(unsigned k=0;k<bytes/4;k++) {
        unsigned srcIndex=mode==1?(1799-k%1800)*2880+k/1800:k;
        if(output[k]!=(srcIndex|(mode==2?0:0xff000000u))) {fprintf(stderr,"mismatch %u %u\n",mode,k);return 6;}
      }
      if(i>=0) printf("%.6f,%d,%s,%.2f,%.2f,%.2f,%.2f,%.2f\n",start-origin,i,
        mode==2?"blit":mode?"turn":"straight",1e6*(sent-start),1e6*(gs-start),1e6*(gs-sent),1e6*(ge-gs),1e6*(end-ge));
      fflush(stdout);
      usleep(pauseUs);
    }
  }
  return 0;
}
