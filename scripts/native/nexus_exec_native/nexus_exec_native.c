/*
 * nexus_exec_native.c - small C helper loaded by NEXUS' Python layer via
 * ctypes. Builds to a shared library (DLL on Windows, .so on POSIX) with the
 * system C compiler and no external dependencies.
 *
 * Exports:
 *   uint64_t nexus_now_ns(void);
 *   uint64_t nexus_hash64(const void *data, size_t len);
 *   int      nexus_available_parallelism(void);
 *   int      nexus_set_unlimited(int enabled);
 *   int      nexus_unlimited_enabled(void);
 *   const char *nexus_native_version(void);
 */

#if !defined(_WIN32)
#ifndef _POSIX_C_SOURCE
#define _POSIX_C_SOURCE 200809L
#endif
#endif

#if defined(_WIN32)
#ifndef _WIN32_WINNT
#define _WIN32_WINNT 0x0601
#endif
#ifndef WIN32_LEAN_AND_MEAN
#define WIN32_LEAN_AND_MEAN
#endif
#include <windows.h>
#else
#include <time.h>
#include <unistd.h>
#endif

#include <stddef.h>
#include <stdint.h>

#if defined(_WIN32)
#define NEXUS_API __declspec(dllexport)
#else
#define NEXUS_API __attribute__((visibility("default")))
#endif

static volatile int nexus_unlimited_flag = 0;

NEXUS_API uint64_t nexus_now_ns(void) {
#if defined(_WIN32)
    static LARGE_INTEGER frequency;
    static LONG initialized = 0;
    LARGE_INTEGER counter;
    uint64_t freq;
    uint64_t ticks;
    uint64_t seconds;
    uint64_t remainder;

    if (!initialized) {
        if (!QueryPerformanceFrequency(&frequency)) {
            return 0;
        }
        InterlockedExchange(&initialized, 1);
    }
    if (!QueryPerformanceCounter(&counter)) {
        return 0;
    }
    freq = (uint64_t)frequency.QuadPart;
    if (freq == 0) {
        return 0;
    }
    ticks = (uint64_t)counter.QuadPart;
    seconds = ticks / freq;
    remainder = ticks % freq;
    return seconds * 1000000000ULL + (remainder * 1000000000ULL) / freq;
#else
    struct timespec ts;
    if (clock_gettime(CLOCK_MONOTONIC, &ts) != 0) {
        return 0;
    }
    return (uint64_t)ts.tv_sec * 1000000000ULL + (uint64_t)ts.tv_nsec;
#endif
}

NEXUS_API uint64_t nexus_hash64(const void *data, size_t len) {
    /* FNV-1a, 64-bit. Latency-bounded and allocation-free for hot paths. */
    const unsigned char *bytes = (const unsigned char *)data;
    uint64_t hash = 14695981039346656037ULL;
    size_t index;

    if (bytes == NULL) {
        return hash;
    }
    for (index = 0; index < len; ++index) {
        hash ^= (uint64_t)bytes[index];
        hash *= 1099511628211ULL;
    }
    return hash;
}

NEXUS_API int nexus_available_parallelism(void) {
#if defined(_WIN32)
    DWORD count = GetActiveProcessorCount(ALL_PROCESSOR_GROUPS);
    return count > 0 ? (int)count : 1;
#else
    long count = sysconf(_SC_NPROCESSORS_ONLN);
    return count > 0 ? (int)count : 1;
#endif
}

NEXUS_API int nexus_set_unlimited(int enabled) {
    int previous = nexus_unlimited_flag;
    nexus_unlimited_flag = enabled ? 1 : 0;
    return previous;
}

NEXUS_API int nexus_unlimited_enabled(void) {
    return nexus_unlimited_flag;
}

NEXUS_API const char *nexus_native_version(void) {
    return "1.0.0";
}
