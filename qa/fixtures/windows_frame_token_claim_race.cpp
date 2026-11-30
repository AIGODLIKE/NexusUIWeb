#include <windows.h>

#include <cstdint>
#include <cstring>

#include "nexus_web_windows_frame_shared.h"

extern "C" int nexus_bridge_finalize_claimed_frame_token(
    NexusWebWindowsFrameHandleToken* token,
    const NexusWebWindowsFrameHandleToken* expected,
    NexusWebWindowsFrameHandleToken* out_claimed,
    int* out_reoffered);

namespace {

struct RaceFixture {
  NexusWebWindowsFrameHandleToken token{};
  HANDLE host_prechecked = nullptr;
  HANDLE replacement_published = nullptr;
};

void FillToken(NexusWebWindowsFrameHandleToken* token,
               std::uint64_t generation,
               std::uint64_t sequence,
               std::uint64_t handle) {
  std::memset(token, 0, sizeof(*token));
  token->helper_pid = 101u;
  token->helper_session_id = 7u;
  token->host_pid = 202u;
  token->ring_slot = 1u;
  token->helper_creation_time = 303u;
  token->generation = generation;
  token->token_sequence = sequence;
  token->helper_handle = handle;
}

DWORD WINAPI ReplaceToken(void* context) {
  auto* fixture = static_cast<RaceFixture*>(context);
  if (WaitForSingleObject(fixture->host_prechecked, INFINITE) != WAIT_OBJECT_0) {
    return 1u;
  }
  if (InterlockedCompareExchange(
          reinterpret_cast<volatile LONG*>(&fixture->token.state),
          NEXUS_WEB_WINDOWS_FRAME_TOKEN_REVOKED,
          NEXUS_WEB_WINDOWS_FRAME_TOKEN_OFFERED) !=
      NEXUS_WEB_WINDOWS_FRAME_TOKEN_OFFERED) {
    return 2u;
  }
  fixture->token.state = NEXUS_WEB_WINDOWS_FRAME_TOKEN_PREPARED;
  fixture->token.generation = 22u;
  fixture->token.token_sequence = 2002u;
  fixture->token.helper_handle = 0xB002u;
  MemoryBarrier();
  InterlockedExchange(
      reinterpret_cast<volatile LONG*>(&fixture->token.state),
      NEXUS_WEB_WINDOWS_FRAME_TOKEN_OFFERED);
  return SetEvent(fixture->replacement_published) ? 0u : 3u;
}

}  // namespace

int main() {
  RaceFixture fixture;
  NexusWebWindowsFrameHandleToken expected{};
  NexusWebWindowsFrameHandleToken claimed{};
  int reoffered = 0;
  int duplicate_attempts = 0;
  FillToken(&fixture.token, 11u, 1001u, 0xA001u);
  fixture.token.state = NEXUS_WEB_WINDOWS_FRAME_TOKEN_OFFERED;
  expected = fixture.token;
  fixture.host_prechecked = CreateEventW(nullptr, TRUE, FALSE, nullptr);
  fixture.replacement_published = CreateEventW(nullptr, TRUE, FALSE, nullptr);
  if (fixture.host_prechecked == nullptr || fixture.replacement_published == nullptr) {
    return 10;
  }
  HANDLE producer = CreateThread(nullptr, 0, ReplaceToken, &fixture, 0, nullptr);
  if (producer == nullptr || !SetEvent(fixture.host_prechecked) ||
      WaitForSingleObject(fixture.replacement_published, INFINITE) !=
          WAIT_OBJECT_0) {
    return 11;
  }
  if (InterlockedCompareExchange(
          reinterpret_cast<volatile LONG*>(&fixture.token.state),
          NEXUS_WEB_WINDOWS_FRAME_TOKEN_CLAIMED,
          NEXUS_WEB_WINDOWS_FRAME_TOKEN_OFFERED) !=
      NEXUS_WEB_WINDOWS_FRAME_TOKEN_OFFERED) {
    return 12;
  }
  if (nexus_bridge_finalize_claimed_frame_token(
          &fixture.token, &expected, &claimed, &reoffered)) {
    ++duplicate_attempts;
  }
  const DWORD producer_wait = WaitForSingleObject(producer, INFINITE);
  DWORD producer_exit = 0u;
  const BOOL producer_exit_ok = GetExitCodeThread(producer, &producer_exit);
  CloseHandle(producer);
  CloseHandle(fixture.replacement_published);
  CloseHandle(fixture.host_prechecked);
  if (producer_wait != WAIT_OBJECT_0 || !producer_exit_ok || producer_exit != 0u) {
    return 13;
  }
  if (duplicate_attempts != 0 || reoffered == 0 ||
      fixture.token.state != NEXUS_WEB_WINDOWS_FRAME_TOKEN_OFFERED ||
      fixture.token.generation != 22u ||
      fixture.token.token_sequence != 2002u ||
      fixture.token.helper_handle != 0xB002u) {
    return 14;
  }
  return 0;
}
