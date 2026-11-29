/* VU3INI MorseMate - thin C ABI shim over e04/HamNoise (MIT) CW denoiser */
#include <stdbool.h>
#include <stdlib.h>
#include "denoise_audio.h"
#include "cw_model_weights.h"
#ifdef _WIN32
#define HN_EXPORT __declspec(dllexport)
#else
#define HN_EXPORT __attribute__((visibility("default")))
#endif
HN_EXPORT int hn_hop_length(void) { return DENOISE_HOP_LENGTH; }
HN_EXPORT int hn_sample_rate(void) { return DENOISE_SAMPLE_RATE; }
HN_EXPORT void *hn_create(void) {
    denoise_stream_t *s = (denoise_stream_t *)malloc(sizeof(*s));
    if (!s) return NULL;
    if (denoise_stream_init(s) != 0) { free(s); return NULL; }
    return s;
}
HN_EXPORT void hn_destroy(void *s) { free(s); }
HN_EXPORT void hn_reset(void *s) { if (s) denoise_stream_reset((denoise_stream_t *)s); }
HN_EXPORT int hn_process_hop(void *s, const float *in, float *out) {
    bool produced = false;
    int r = denoise_stream_process_hop((denoise_stream_t *)s, &k_denoise_model, in, out, &produced);
    if (r != 0) return r;
    return produced ? 1 : 0;
}
