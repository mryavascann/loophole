static const uint8_t ABC[32] = {
    'y','b','n','d','r','f','g','8','e','j','k','m','c','p','q','x',
    'o','t','1','u','w','i','s','z','a','3','4','5','h','7','6','9'};
static uint8_t TMP[4096];

static int32_t core(const uint8_t *in, uint32_t n, uint8_t *out, uint32_t cap) {
    uint32_t held = 0, bits = 0, w = 0, col = 0, i;
    for (i = 0; i < n; i++) {
        held = (held << 8) | in[i];
        bits += 8;
        while (bits >= 5) {
            bits -= 5;
            if (col == 52) {
                if (w >= cap) return -(1 * 65536 + (int32_t)i);
                out[w++] = '\n';
                col = 0;
            }
            if (w >= cap) return -(1 * 65536 + (int32_t)i);
            out[w++] = ABC[(held >> bits) & 31];
            col++;
        }
        held &= (1u << bits) - 1u;
    }
    if (bits > 0) {
        if (w >= cap) return -(2 * 65536 + (int32_t)n);
        out[w++] = ABC[(held << (5 - bits)) & 31];
        col++;
    }
    while (col % 8 != 0) {
        if (w >= cap) return -(3 * 65536 + (int32_t)n);
        out[w++] = '=';
        col++;
    }
    return (int32_t)w;
}

static int32_t post(const uint8_t *q, uint32_t m, uint8_t *out, uint32_t cap) {
    uint32_t i, w = 0, acc = 2914307u;
    uint8_t p = 91;
    for (i = 0; i < m; i++) {
        uint8_t c = q[i];
        acc = acc * 16777619u + (c ^ ((int8_t)p + 7));
        uint8_t v = (uint8_t)(c ^ (((int8_t)p >> 2) + (acc < 9u ? 3 : (int32_t)(i % 5))));
        if ((v & 15) == 4) {
            if (w + 2 > cap) return -(11 * 65536 + (int32_t)i);
            out[w++] = 200;
            out[w++] = (uint8_t)(v ^ 77);
        } else {
            if (w >= cap) return -(11 * 65536 + (int32_t)i);
            out[w++] = v;
        }
        p = c;
    }
    if (w + 2 > cap) return -(12 * 65536 + (int32_t)m);
    out[w++] = (uint8_t)(acc >> 16);
    out[w++] = (uint8_t)(acc >> 8);
    return (int32_t)w;
}

int32_t target(const uint8_t *in, uint32_t n, uint8_t *out, uint32_t cap) {
    int32_t r = core(in, n, TMP, cap < 4096u ? cap : 4096u);
    if (r < 0) return r;
    return post(TMP, (uint32_t)r, out, cap);
}
