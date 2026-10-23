// SPDX-License-Identifier: GPL-2.0-or-later
#include "recomp_runtime.h"

#include <signal.h>
#include <stdatomic.h>

static _Atomic(RecompGpuFaultHandler) g_gpu_fault_handler = NULL;

void recomp_set_gpu_fault_handler(RecompGpuFaultHandler handler) {
  atomic_store_explicit(&g_gpu_fault_handler, handler, memory_order_release);
}

int recomp_dispatch_gpu_fault(int signal_number, void *ucontext,
                              void *fault_address) {
  if (signal_number != SIGSEGV && signal_number != SIGBUS)
    return 0;

  RecompGpuFaultHandler handler =
      atomic_load_explicit(&g_gpu_fault_handler, memory_order_acquire);
  return handler ? handler(ucontext, fault_address) != 0 : 0;
}
