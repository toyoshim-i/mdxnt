#include <stdint.h>
typedef unsigned char Uchar, byte;
typedef unsigned short Ushort, word;
typedef unsigned int Uint;
typedef signed char offset;
typedef union { struct { byte l,h; } B; word W; } pair;
#define TRUE 1
#define FALSE 0
#define INLINE static inline
#define MIN(a,b) ((a)<(b)?(a):(b))
extern int verbose_z80;
