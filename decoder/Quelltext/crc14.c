/* CRC-14 fuer FT8 (Polynom 0x2757), gleichwertig zu boost::augmented_crc<14,0x2757> in WSJT-X lib/crc14.cpp */
#include <stdbool.h>
static unsigned short aug_crc14(unsigned char const *data, int length)
{
  unsigned int rem = 0;
  for (int i = 0; i < length; ++i)
    for (int b = 7; b >= 0; --b) {
      unsigned int top = (rem >> 13) & 1u;
      rem = ((rem << 1) | ((data[i] >> b) & 1u)) & 0x3FFFu;
      if (top) rem ^= 0x2757u;
    }
  return (unsigned short)rem;
}
short crc14(unsigned char const *data, int length) { return (short)aug_crc14(data, length); }
bool crc14_check(unsigned char const *data, int length) { return aug_crc14(data, length) == 0; }
