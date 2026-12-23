#include <stdlib.h>
#include <ctype.h>
#include <string.h>
#include "src/util/engine_services.h"

CommandArgs* CommandArgs::InitArgs()
{
    count = 0;
    return this;
}

char* CommandArgs::GetArg(int index, char* default_val)
{
    if (index < 0 || index >= count)
        return default_val;
    return args[index];
}

int CommandArgs::GetIntArg(int index, int default_val)
{
    if (index < 0 || index >= count)
        return default_val;
    return atoi(args[index]);
}

float CommandArgs::GetFloatArg(int index, float default_val)
{
    if (index < 0 || index >= count)
        return default_val;
    return (float)atof(args[index]);
}

void CommandArgs::Tokenize(char* text, char* end)
{
    char* p = buffer;

    if (end == 0)
        end = text + strlen(text);

    count = 0;

    while (1) {
        while (text != end && isspace(*text))
            text++;

        if (text == end)
            return;

        if (*text == '#')
            return;

        if (count < 0x14) {
            args[count] = p;
            count++;
        }

        while (text != end) {
            if (isspace(*text))
                break;
            if (*text == '#')
                break;
            if (p >= &buffer[0x7e])
                break;
            *p = *text;
            p++;
            text++;
        }

        *p = 0;
        p++;
    }
}
