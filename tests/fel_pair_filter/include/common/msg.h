#pragma once
void harness_log(const char *level, const char *fmt, ...);
#define MP_VERBOSE(obj, ...) ((void)(obj), harness_log("v", __VA_ARGS__))
#define MP_WARN(obj, ...) ((void)(obj), harness_log("w", __VA_ARGS__))
