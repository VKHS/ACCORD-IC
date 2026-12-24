// Loop and memory directives, written once for the two HLS tools the kernels go through.
//
//   Vitis HLS    __SYNTHESIS__ is defined: the macros become HLS pragmas
//   Bambu        __BAMBU__ is defined: innermost loops without control flow are pipelined by the tool itself, so
//                only the directives it knows are emitted
//   g++          nothing is emitted; the directives never change a result
//
// ACCORD_PIPELINE             the loop starts an iteration every cycle
// ACCORD_PIPELINE2            ... every second cycle: an iteration reads four entries of memories with two ports
// ACCORD_LANES for (...) { ACCORD_UNROLL ... }
//                             all iterations of the (small, fixed) loop are done in the same cycle; one tool wants
//                             the directive before the loop, the other inside it
// ACCORD_INLINE               the function becomes part of its callers. A function that stays one and is called for two
//                             different memories would reach them over a bus, which these IPs do not have
#pragma once

#define ACCORD_DO_PRAGMA(x) _Pragma(#x)
#if defined(__BAMBU__)
#define ACCORD_PIPELINE
#define ACCORD_PIPELINE2
#define ACCORD_LANES ACCORD_DO_PRAGMA(clang loop unroll(full))
#define ACCORD_UNROLL
#define ACCORD_INLINE __attribute__((always_inline))
#elif defined(__SYNTHESIS__)
#define ACCORD_PIPELINE ACCORD_DO_PRAGMA(HLS PIPELINE II = 1)
#define ACCORD_PIPELINE2 ACCORD_DO_PRAGMA(HLS PIPELINE II = 2)
#define ACCORD_LANES
#define ACCORD_UNROLL ACCORD_DO_PRAGMA(HLS UNROLL)
#define ACCORD_INLINE
#else
#define ACCORD_PIPELINE
#define ACCORD_PIPELINE2
#define ACCORD_LANES
#define ACCORD_UNROLL
#define ACCORD_INLINE
#endif
