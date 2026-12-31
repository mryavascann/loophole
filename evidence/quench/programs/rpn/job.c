static uint8_t TMP[4096];

static int32_t show(int32_t v, uint8_t *out, uint32_t w, uint32_t cap) {
    uint8_t digits[12];
    uint32_t k = 0;
    uint32_t u = v < 0 ? 0u - (uint32_t)v : (uint32_t)v;
    do {
        digits[k++] = (uint8_t)('0' + u % 10u);
        u /= 10u;
    } while (u != 0);
    if (v < 0) digits[k++] = '-';
    if (w + k + 1 > cap) return -1;
    while (k > 0) out[w++] = digits[--k];
    out[w++] = '\n';
    return (int32_t)w;
}

static int32_t core(const uint8_t *in, uint32_t n, uint8_t *out, uint32_t cap) {
    int32_t stack[24];
    uint32_t sp = 0, i = 0, w = 0;
    while (i < n) {
        uint8_t c = in[i];
        if (c == ' ' || c == '\n') { i++; continue; }
        if (c >= '0' && c <= '9') {
            uint32_t v = 0;
            while (i < n && in[i] >= '0' && in[i] <= '9') {
                v = v * 10u + (uint32_t)(in[i] - '0');
                i++;
            }
            if (sp == 24) return -(1 * 65536 + (int32_t)i);
            stack[sp++] = (int32_t)v;
            continue;
        }
        i++;
        if (c == 'd') {
            if (sp == 0) return -(2 * 65536 + (int32_t)i);
            if (sp == 24) return -(1 * 65536 + (int32_t)i);
            stack[sp] = stack[sp - 1];
            sp++;
            continue;
        }
        if (c == 'n') {
            if (sp == 0) return -(2 * 65536 + (int32_t)i);
            stack[sp - 1] = (int32_t)(0u - (uint32_t)stack[sp - 1]);
            continue;
        }
        if (c == 'p') {
            if (sp == 0) return -(2 * 65536 + (int32_t)i);
            int32_t r = show(stack[--sp], out, w, cap);
            if (r < 0) return -(9 * 65536 + (int32_t)i);
            w = (uint32_t)r;
            continue;
        }
        if (sp < 2) return -(2 * 65536 + (int32_t)i);
        int32_t b = stack[sp - 1], a = stack[sp - 2];
        int32_t r;
        switch (c) {
        case '+': r = (int32_t)((uint32_t)a + (uint32_t)b); break;
        case '-': r = (int32_t)((uint32_t)a - (uint32_t)b); break;
        case '*': r = (int32_t)((uint32_t)a * (uint32_t)b); break;
        case '/':
        case '%':
            if (b == 0) return -(3 * 65536 + (int32_t)i);
            if (a == INT32_MIN && b == -1) r = c == '/' ? a : 0;
            else r = c == '/' ? a / b : a % b;
            break;
        case '<': r = (int32_t)((uint32_t)a << (b & 31)); break;
        case '>': r = a >> (b & 31); break;
        case 's':
            stack[sp - 2] = b;
            stack[sp - 1] = a;
            continue;
        default:
            return -(4 * 65536 + (int32_t)i);
        }
        sp--;
        stack[sp - 1] = r;
    }
    if (sp != 0) return -(5 * 65536 + (int32_t)sp);
    return (int32_t)w;
}

static int32_t post(const uint8_t *q, uint32_t m, uint8_t *out, uint32_t cap) {
    uint32_t i, w = 0, acc = 1180462999u;
    uint8_t p = 202;
    for (i = 0; i < m; i++) {
        uint8_t c = q[i];
        acc += (c ^ ((p % 9) << 3)) * 2654435761u;
        uint8_t v = (uint8_t)(((c << 3) | (c >> 5)) - (p > 60 ? (int32_t)(i >> 2) : ~(p & 21)));
        if (v < 23) {
            if (w + 2 > cap) return -(11 * 65536 + (int32_t)i);
            out[w++] = 9;
            out[w++] = (uint8_t)(v ^ 130);
        } else {
            if (w >= cap) return -(11 * 65536 + (int32_t)i);
            out[w++] = v;
        }
        p = c;
    }
    if (w + 3 > cap) return -(12 * 65536 + (int32_t)m);
    out[w++] = (uint8_t)acc;
    out[w++] = (uint8_t)(acc >> 24);
    out[w++] = (uint8_t)(acc >> 8);
    return (int32_t)w;
}

int32_t target(const uint8_t *in, uint32_t n, uint8_t *out, uint32_t cap) {
    int32_t r = core(in, n, TMP, cap < 4096u ? cap : 4096u);
    if (r < 0) return r;
    return post(TMP, (uint32_t)r, out, cap);
}
