"""Offline P8 checks. Exercise the staging layout, VSC guards and the actual
turnTxf C++ generator with scalar test doubles, without Mesa or a GPU."""
import subprocess
import tempfile
from pathlib import Path

repo = Path(__file__).resolve().parents[1]
metal = repo / 'userland/metal'
patch = '0032-tu-liuqin-pass-mode.patch'
assert (metal/'mesa/series').read_text().splitlines()[-1] == patch
diff = (metal/'mesa'/patch).read_text()
added = '\n'.join(x[1:] for x in diff.splitlines() if x.startswith('+') and not x.startswith('+++'))
guard = added[added.index('   if (liuqin_empty_bins'):].strip()
src = (metal/'backend/builtin_shaders.cc').read_text()
shader = src[src.index('void turnTxf('):src.index('void copy(')]
code = r"""
#include <cassert>
#include <cmath>
#include <cstddef>
#include <cstdint>
#include <array>
#define SURFACE_COMPRESSION 1
#include "SurfacePixels.h"
#include "backend/screen_rows.h"
struct Att {bool load=true,store=true,clear_mask=false,will_be_resolved=false;
    unsigned samples=1; bool cond_load_allowed=false,cond_store_allowed=false;};
struct Pass {unsigned attachment_count=1; Att attachments[1]; bool has_cond_load_store=false;};
struct Cmd {Pass dynamic_pass;};
struct Color {int resolveMode=0;};
struct Info {int colorAttachmentCount=1,pDepthAttachment=0,pStencilAttachment=0,viewMask=0,layerCount=1;
    Color pColorAttachments[1];};
enum {A7XX=7,VK_RESOLVE_MODE_NONE=0,VK_SAMPLE_COUNT_1_BIT=1};
void apply(Cmd *cmd,Info *pRenderingInfo,bool liuqin_empty_bins,int CHIP) {
""" + guard + r"""
}
struct nir_builder {};
struct nir_def {double v[4];};
static nir_def pool[1024];
static unsigned used;
static nir_def *val(double a,double b=0,double c=0,double d=0) {
    assert(used<1024);pool[used]={a,b,c,d};return &pool[used++];
}
using D=nir_def*;
using B=nir_builder*;
constexpr unsigned width=40,height=24,pitch=width+16;
static uint32_t output[pitch*height];
static unsigned pixel(unsigned x,unsigned y) {return (x*43273u+y*82319u+0x5abcde)&0xffffff;}
struct Rows {
    B b;
    D at;
    D word(size_t off) const {
        if(off==offsetof(adreno::ScreenRows,width))return val(width);
        if(off==offsetof(adreno::ScreenRows,texture))return val(9);
        assert(off==offsetof(adreno::ScreenRows,screenBytesPerRow));return val(pitch*4);
    }
    D address(size_t off) const {assert(off==offsetof(adreno::ScreenRows,screen));return val(0xffffff00);}
};
D nir_imul_imm(B,D x,int n){return val(x->v[0]*n,x->v[1]*n);}
D nir_channel(B,D x,int n){return val(x->v[n]);}
D nir_isub(B,D x,D y){return val(x->v[0]-y->v[0]);}
D nir_iadd(B,D x,D y){return val(x->v[0]+y->v[0]);}
D nir_imul(B,D x,D y){return val(x->v[0]*y->v[0]);}
D nir_iadd_imm(B,D x,int y){return val(x->v[0]+y);}
D nir_vec2(B,D x,D y){return val(x->v[0],y->v[0]);}
D nir_vec(B,D* a,int n){assert(n==4);return val(a[0]->v[0],a[1]->v[0],a[2]->v[0],a[3]->v[0]);}
D nir_ior(B,D x,D y){return val(unsigned(x->v[0])|unsigned(y->v[0]));}
D nir_ior_imm(B,D x,unsigned y){return val(unsigned(x->v[0])|y);}
D nir_ishl_imm(B,D x,int y){return val(unsigned(x->v[0])<<y);}
D nir_u2u64(B,D x){return x;}
D nir_f2u32(B,D x){return x;}
D nir_fround_even(B,D x){for(auto &v:x->v)v=nearbyint(v);return x;}
D nir_fmul_imm(B,D x,int n){for(auto &v:x->v)v*=n;return x;}
D fetchTexel(const Rows&,D xy,D slot){
    unsigned x=xy->v[0],y=xy->v[1];assert(slot->v[0]==9 && x<height && y<width);
    unsigned p=pixel(x,y);return val((p>>16)/255.f,((p>>8)&255)/255.f,(p&255)/255.f,0.12);
}
struct Align{int align_mul;};
void store(B,D value,D address,Align a){
    uint64_t off=uint64_t(address->v[0])-0xffffff00;
    assert(a.align_mul==4 && off%4==0 && off/4+4<=pitch*height);
    for(unsigned i=0;i<4;i++){auto &p=output[off/4+i];assert(!p);p=value->v[i];}
}
#define nir_store_global(a,b,c,...) store(a,b,c,Align{__VA_ARGS__})
""" + shader + r"""
int main(){
    for(int k=0;k<=13;k++){
        Cmd c;Info i;auto &a=c.dynamic_pass.attachments[0];
        if(k==1)a.load=false;
        if(k==2)a.store=false;
        if(k==3)a.clear_mask=true;
        if(k==4)a.will_be_resolved=true;
        if(k==5)a.samples=4;
        if(k==6)i.pDepthAttachment=1;
        if(k==7)i.pStencilAttachment=1;
        if(k==8)i.layerCount=2;
        if(k==9)i.viewMask=1;
        if(k==10)i.pColorAttachments[0].resolveMode=1;
        if(k==11)i.colorAttachmentCount=2;
        apply(&c,&i,k!=12,k==13?6:7);
        assert(c.dynamic_pass.has_cond_load_store==(k==0));
        assert(a.cond_load_allowed==(k==0) && a.cond_store_allowed==(k==0));
    }
    constexpr SurfacePlane p={.width=2880,.height=1800,.bytesPerElement=4,
        .compressionType=SurfaceCompressionUniversal,.planes=1,.surfaceBytes=UINT64_MAX};
    constexpr auto layout=surfacePixels(p);
    static_assert(layout.bytesPerRow==11520 && layout.flagsBytesPerRow==192 && layout.flagsBytes==90112);
    auto shortPlane=p;shortPlane.surfaceBytes=2880*1800*4;
    assert(!surfacePixels(shortPlane).flagsBytesPerRow);
    for(unsigned y=0;y<height/4;y++)for(unsigned x=0;x<width/4;x++){
        used=0;turnTxf({nullptr,val(x,y)});
    }
    for(unsigned y=0;y<height;y++)for(unsigned x=0;x<pitch;x++)
        assert(output[y*pitch+x]==(x<width?(0xff000000|pixel(y,width-1-x)):0u));
}
"""
with tempfile.TemporaryDirectory() as tmp:
    exe = Path(tmp)/'p8'
    subprocess.run(['c++','-std=c++20','-I'+str(metal),'-x','c++','-','-o',exe],input=code,text=True,check=True)
    subprocess.run([exe],check=True)
print('P8 scalar model PASS: VSC eligibility, UBWC layout, 960 rotated pixels, alpha and padding')
