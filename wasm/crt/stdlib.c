#include <stddef.h>

int isspace(int c)
{
    return c == ' ' || (c >= 9 && c <= 13);
}

static int digit(int c)
{
    return c >= '0' && c <= '9';
}

int atoi(const char* s)
{
    unsigned int v = 0;
    int neg = 0;
    while (isspace((unsigned char)*s))
        s++;
    if (*s == '-' || *s == '+')
        neg = *s++ == '-';
    while (digit(*s))
        v = v * 10 + (unsigned int)(*s++ - '0');
    return neg ? -(int)v : (int)v;
}

double atof(const char* s)
{
    unsigned long long m = 0;
    int exp10 = 0;
    int neg = 0;
    int seen = 0;
    while (isspace((unsigned char)*s))
        s++;
    if (*s == '-' || *s == '+')
        neg = *s++ == '-';
    while (digit(*s)) {
        seen = 1;
        if (m < 100000000000000000ull)
            m = m * 10 + (unsigned long long)(*s - '0');
        else
            exp10++;
        s++;
    }
    if (*s == '.') {
        s++;
        while (digit(*s)) {
            seen = 1;
            if (m < 100000000000000000ull) {
                m = m * 10 + (unsigned long long)(*s - '0');
                exp10--;
            }
            s++;
        }
    }
    if (!seen)
        return 0.0;
    if (*s == 'e' || *s == 'E') {
        const char* t = s + 1;
        int eneg = 0;
        int e = 0;
        if (*t == '-' || *t == '+')
            eneg = *t++ == '-';
        if (digit(*t)) {
            while (digit(*t)) {
                if (e < 10000)
                    e = e * 10 + (*t - '0');
                t++;
            }
            exp10 += eneg ? -e : e;
        }
    }
    double v = (double)m;
    if (m < (1ull << 53) && exp10 >= -22 && exp10 <= 22) {
        double p = 1.0;
        int k = exp10 < 0 ? -exp10 : exp10;
        while (k-- > 0)
            p *= 10.0;
        v = exp10 < 0 ? v / p : v * p;
        return neg ? -v : v;
    }
    while (exp10 > 0 && exp10--)
        v *= 10.0;
    while (exp10 < 0 && exp10++)
        v /= 10.0;
    return neg ? -v : v;
}
