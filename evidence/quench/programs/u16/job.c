static uint8_t TMP[4096];

static uint32_t unit(const uint8_t *in, uint32_t at, int big) {
    return big ? ((uint32_t)in[at] << 8) | in[at + 1] : ((uint32_t)in[at + 1] << 8) | in[at];
}

static int32_t core(const uint8_t *in, uint32_t n, uint8_t *out, uint32_t cap) {
    uint32_t i = 0, w = 0, bad = 0;
    int big = 0;
    if (n >= 2) {
        if (in[0] == 0xFE && in[1] == 0xFF) { big = 1; i = 2; }
        else if (in[0] == 0xFF && in[1] == 0xFE) { i = 2; }
    }
    while (i + 1 < n) {
        uint32_t c = unit(in, i, big);
        i += 2;
        if (c >= 0xD800 && c < 0xDC00) {
            uint32_t d = 0;
            if (i + 1 < n) d = unit(in, i, big);
            if (d >= 0xDC00 && d < 0xE000) {
                c = 0x10000 + ((c - 0xD800) << 10) + (d - 0xDC00);
                i += 2;
            } else {
                c = 0xFFFD;
                bad++;
            }
        } else if (c >= 0xDC00 && c < 0xE000) {
            c = 0xFFFD;
            bad++;
        }
        if (bad > 6) return -(2 * 65536 + (int32_t)i);
        if (c == 0) return -(3 * 65536 + (int32_t)i);
        if (c == 13) {
            if (i + 1 < n && unit(in, i, big) == 10) continue;
            c = 10;
        }
        if (c < 0x80) {
            if (w + 1 > cap) return -(1 * 65536 + (int32_t)i);
            out[w++] = (uint8_t)c;
        } else if (c < 0x800) {
            if (w + 2 > cap) return -(1 * 65536 + (int32_t)i);
            out[w++] = (uint8_t)(0xC0 | (c >> 6));
            out[w++] = (uint8_t)(0x80 | (c & 63));
        } else if (c < 0x10000) {
            if (w + 3 > cap) return -(1 * 65536 + (int32_t)i);
            out[w++] = (uint8_t)(0xE0 | (c >> 12));
            out[w++] = (uint8_t)(0x80 | ((c >> 6) & 63));
            out[w++] = (uint8_t)(0x80 | (c & 63));
        } else {
            if (w + 4 > cap) return -(1 * 65536 + (int32_t)i);
            out[w++] = (uint8_t)(0xF0 | (c >> 18));
            out[w++] = (uint8_t)(0x80 | ((c >> 12) & 63));
            out[w++] = (uint8_t)(0x80 | ((c >> 6) & 63));
            out[w++] = (uint8_t)(0x80 | (c & 63));
        }
    }
    if (i < n) return -(4 * 65536 + (int32_t)i);
    return (int32_t)w;
}

static int32_t post(const uint8_t *q, uint32_t m, uint8_t *out, uint32_t cap) {
    uint32_t i, w = 0, acc = 40961u;
    uint8_t p = 170;
    for (i = 0; i < m; i++) {
        uint8_t c = q[i];
        acc = ((acc << 21) | (acc >> 11)) ^ (c + (~(p >> 1) & 0x5A));
        uint8_t v = (uint8_t)(c + ((int8_t)p < (int32_t)(i & 31) ? (p * 3) ^ 91 : -(p / 7)));
        if ((int8_t)v < -100) {
            if (w + 2 > cap) return -(11 * 65536 + (int32_t)i);
            out[w++] = 31;
            out[w++] = (uint8_t)(v ^ 208);
        } else {
            if (w >= cap) return -(11 * 65536 + (int32_t)i);
            out[w++] = v;
        }
        p = c;
    }
    if (w >= cap) return -(12 * 65536 + (int32_t)m);
    out[w++] = (uint8_t)(acc >> 16);
    return (int32_t)w;
}

int32_t target(const uint8_t *in, uint32_t n, uint8_t *out, uint32_t cap) {
    int32_t r = core(in, n, TMP, cap < 4096u ? cap : 4096u);
    if (r < 0) return r;
    return post(TMP, (uint32_t)r, out, cap);
}
