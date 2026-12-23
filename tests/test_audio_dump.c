// SPDX-License-Identifier: GPL-2.0-or-later
// Exercise the callback's bounded queue without opening a host audio device.
#include "../runtime/modules/libSceAudioOut/ps4_audioout.c"
#include <assert.h>

static _Atomic bool waiter_entered;
static bool waiter_result;
static void *wait_for_room(void *unused) {
  (void)unused;
  pthread_mutex_lock(&g_audio_lock);
  atomic_store(&waiter_entered, true);
  waiter_result = audio_port_wait_room(&g_ports[1], 1);
  pthread_mutex_unlock(&g_audio_lock);
  return NULL;
}

int main(void) {
  g_dump = tmpfile();
  assert(g_dump);
  g_dump_packets = calloc(DUMP_PACKET_COUNT, sizeof(*g_dump_packets));
  assert(g_dump_packets);
  wav_write_header(g_dump, 0);
  float pcm[DUMP_PACKET_FRAMES * 2];
  for (size_t i = 0; i < DUMP_PACKET_FRAMES * 2; ++i) pcm[i] = 0.25f;
  // Deliberately hold the writer back: the callback must return, and overflow
  // must preserve duration as silence instead of joining unrelated samples.
  for (unsigned i = 0; i < DUMP_PACKET_COUNT + 3; ++i)
    dump_write(pcm, DUMP_PACKET_FRAMES);
  assert(g_dump_dropped == 3 * DUMP_PACKET_FRAMES);
  atomic_store(&g_dump_stop, true);
  dump_writer_main(NULL);
  const uint64_t expected = (DUMP_PACKET_COUNT + 3) * DUMP_PACKET_FRAMES;
  assert(g_dump_frames == expected);
  assert(g_dump_tail == g_dump_head);
  assert(fseek(g_dump, 44, SEEK_SET) == 0);
  for (uint64_t i = 0; i < expected * 2; ++i) {
    float sample = -1;
    assert(fread(&sample, sizeof(sample), 1, g_dump) == 1);
    assert(sample == (i < (uint64_t)DUMP_PACKET_COUNT * DUMP_PACKET_FRAMES * 2 ? 0.25f : 0.0f));
  }
  fclose(g_dump);
  free(g_dump_packets);
  // Close/reopen can reuse a public port number while a producer is asleep.
  // Its old grain must not be accepted by the new stream.
  g_host_running = true;
  g_last_render_us = get_time_micros();
  g_ports[1] = (Ps4AudioPort){.in_use=1, .handle=1, .generation=1,
                            .length=256, .ring_fill=512, .ring_limit=512};
  pthread_t waiter;
  assert(pthread_create(&waiter, NULL, wait_for_room, NULL) == 0);
  while (!atomic_load(&waiter_entered)) sched_yield();
  pthread_mutex_lock(&g_audio_lock);
  g_ports[1].generation = 2;
  g_ports[1].ring_fill = 0;
  pthread_cond_broadcast(&g_audio_cond);
  pthread_mutex_unlock(&g_audio_lock);
  pthread_join(waiter, NULL);
  assert(!waiter_result);
  puts("PASS: audio dump queue order, overflow, and timeline preservation");
  puts("PASS: stale audio producer rejected after port reuse");
  return 0;
}
