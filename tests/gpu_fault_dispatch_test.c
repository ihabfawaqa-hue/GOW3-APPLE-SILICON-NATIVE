// SPDX-License-Identifier: GPL-2.0-or-later
#include "recomp_runtime.h"

#include <signal.h>
#include <stdio.h>

static int calls;
static int handled;
static void *observed_context;
static void *observed_address;

#define CHECK(condition)                                                       \
  do {                                                                         \
    if (!(condition)) {                                                        \
      fprintf(stderr, "FAIL %s:%d: %s\n", __FILE__, __LINE__, #condition);   \
      return 1;                                                                \
    }                                                                          \
  } while (0)

static int test_gpu_fault_handler(void *ucontext, void *fault_address) {
  ++calls;
  observed_context = ucontext;
  observed_address = fault_address;
  return handled;
}

int main(void) {
  int context = 1;
  int address = 2;
  recomp_set_gpu_fault_handler(test_gpu_fault_handler);

  handled = 1;
  CHECK(recomp_dispatch_gpu_fault(SIGSEGV, &context, &address));
  CHECK(calls == 1 && observed_context == &context &&
        observed_address == &address);
  CHECK(recomp_dispatch_gpu_fault(SIGBUS, &context, &address));
  CHECK(calls == 2);

  handled = 0;
  CHECK(!recomp_dispatch_gpu_fault(SIGSEGV, &context, &address));
  CHECK(calls == 3);
  CHECK(!recomp_dispatch_gpu_fault(SIGTRAP, &context, &address));
  CHECK(calls == 3);

  recomp_set_gpu_fault_handler(NULL);
  CHECK(!recomp_dispatch_gpu_fault(SIGSEGV, &context, &address));
  CHECK(calls == 3);
  puts("gpu-fault-dispatch: PASS (SEGV/BUS first dispatch, fallback, atomic unregister)");
  return 0;
}
