#include <string.h>
#include "quasi88.h"
#include "z80.h"
#include "mdxnt.h"
int verbose_z80;
unsigned char memory[65536], zregs[256], cregs[256];
unsigned long long profile[65536];
unsigned int zwrites, cwrites, unchanged_tone_low;
unsigned short ztrace[4096], ctrace[4096];
static byte reg;
static z80arch cpu;
static byte rd(word a) { return memory[a]; }
static void wr(word a, byte v) { memory[a]=v; }
static byte in(byte p) { (void)p; return 0; }
static void out(byte p, byte v) {
 if (p==0x44) reg=v;
 if (p==0x45) {
  if ((reg==0 || reg==2 || reg==4) && zregs[reg]==v)
   unchanged_tone_low++;
  zregs[reg]=v;
  if (zwrites<4096) ztrace[zwrites]=(reg<<8)|v;
  zwrites++;
 }
}
static void update(void) { cpu.icount=10000000; }
static int ack(void) { return -1; }
void reset_cpu(void) {
 memset(memory,0,sizeof(memory)); memset(zregs,0,sizeof(zregs));
 memset(cregs,0,sizeof(cregs)); memset(profile,0,sizeof(profile));
 memset(&cpu,0,sizeof(cpu)); z80_reset(&cpu);
 cpu.fetch=rd; cpu.mem_read=rd; cpu.mem_write=wr;
 cpu.io_read=in; cpu.io_write=out; cpu.intr_update=update; cpu.intr_ack=ack;
 cpu.icount=10000000; zwrites=cwrites=unchanged_tone_low=0;
}
int run(unsigned int pc, unsigned int a, unsigned int hl, unsigned int de, unsigned int args) {
 cpu.PC.W=pc; cpu.SP.W=0xff00; cpu.AF.B.h=a; cpu.HL.W=hl; cpu.DE.W=de;
 memory[0xff00]=0; memory[0xff01]=0;
 memory[0xff02]=args&255; memory[0xff03]=args>>8;
 int total=0;
 while(cpu.PC.W && total<2000000) {
  word p=cpu.PC.W; int t=z80_emu(&cpu,1); total+=t; profile[p]+=t;
 }
 return cpu.PC.W ? -1 : total;
}
unsigned int result_hl(void) { return cpu.HL.W; }
void clear_counts(void) { zwrites=cwrites=unchanged_tone_low=0; }
void mdxnt_opn_write(uint8_t r,uint8_t v) {
 cregs[r]=v;
 if (cwrites<4096) ctrace[cwrites]=(r<<8)|v;
 cwrites++;
}
void mdxnt_hw_enable_irq(uint8_t v) { mdxnt_opn_write(0x26,v); mdxnt_opn_write(0x27,0x3a); }
void mdxnt_hw_disable_irq(void) { mdxnt_opn_write(0x27,0x30); }
void mdxnt_hw_ack_timer_b(void) { mdxnt_opn_write(0x27,0x3a); }
void mdxnt_enter_crit(void) {}
void mdxnt_leave_crit(void) {}
