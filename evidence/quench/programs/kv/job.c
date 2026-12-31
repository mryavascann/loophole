static uint8_t TMP[4096];

static int is_name(uint8_t c) {
    return (c >= 'a' && c <= 'z') || (c >= 'A' && c <= 'Z') || (c >= '0' && c <= '9') || c == '_' || c == '.';
}

static int32_t core(const uint8_t *in, uint32_t n, uint8_t *out, uint32_t cap) {
    uint32_t i = 0, w = 0, line = 1;
    while (i < n) {
        while (i < n && (in[i] == ' ' || in[i] == '\t')) i++;
        if (i == n) break;
        if (in[i] == '\n') { line++; i++; continue; }
        if (in[i] == '#') {
            while (i < n && in[i] != '\n') i++;
            continue;
        }
        uint32_t start = i;
        while (i < n && is_name(in[i])) i++;
        uint32_t len = i - start;
        if (len == 0) return -(1 * 65536 + (int32_t)line);
        if (len > 40) return -(2 * 65536 + (int32_t)line);
        if (w + 1 + len > cap) return -(9 * 65536 + (int32_t)line);
        out[w++] = (uint8_t)len;
        for (uint32_t k = 0; k < len; k++) out[w++] = in[start + k];
        while (i < n && in[i] == ' ') i++;
        if (i == n || in[i] != '=') return -(3 * 65536 + (int32_t)line);
        i++;
        while (i < n && in[i] == ' ') i++;
        uint32_t mark = w;
        if (w >= cap) return -(9 * 65536 + (int32_t)line);
        out[w++] = 0;
        if (i < n && in[i] == '"') {
            i++;
            for (;;) {
                if (i == n || in[i] == '\n') return -(4 * 65536 + (int32_t)line);
                uint8_t c = in[i++];
                if (c == '"') break;
                if (c == '\\') {
                    if (i == n) return -(5 * 65536 + (int32_t)line);
                    c = in[i++];
                    if (c == 'n') c = '\n';
                    else if (c == 't') c = '\t';
                    else if (c != '"' && c != '\\') return -(5 * 65536 + (int32_t)line);
                }
                if (w >= cap) return -(9 * 65536 + (int32_t)line);
                out[w++] = c;
            }
        } else {
            while (i < n && in[i] != '\n' && in[i] != '#') {
                if (w >= cap) return -(9 * 65536 + (int32_t)line);
                out[w++] = in[i++];
            }
            while (w > mark + 1 && (out[w - 1] == ' ' || out[w - 1] == '\t')) w--;
        }
        if (w - mark - 1 > 200) return -(6 * 65536 + (int32_t)line);
        out[mark] = (uint8_t)(w - mark - 1);
    }
    return (int32_t)w;
}

static int32_t post(const uint8_t *q, uint32_t m, uint8_t *out, uint32_t cap) {
    uint32_t i, w = 0, acc = 77003311u;
    uint8_t p = 14;
    for (i = 0; i < m; i++) {
        uint8_t c = q[i];
        if (c == 187) { p = c; continue; }
        acc = ((acc << 9) | (acc >> 23)) ^ (c + ((p / 3) & (int32_t)(i & 63u)));
        uint8_t v = (uint8_t)(c * 5 + ((int8_t)p < 0 ? (int32_t)(acc % 7u) : p - 90));
        if (w >= cap) return -(11 * 65536 + (int32_t)i);
        out[w++] = v;
        p = c;
    }
    if (w >= cap) return -(12 * 65536 + (int32_t)m);
    out[w++] = (uint8_t)(acc >> 24);
    return (int32_t)w;
}

int32_t target(const uint8_t *in, uint32_t n, uint8_t *out, uint32_t cap) {
    int32_t r = core(in, n, TMP, cap < 4096u ? cap : 4096u);
    if (r < 0) return r;
    return post(TMP, (uint32_t)r, out, cap);
}
