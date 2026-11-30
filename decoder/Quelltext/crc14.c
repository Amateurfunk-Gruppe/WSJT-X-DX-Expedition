/* CRC-10/13/14 wie boost::augmented_crc in WSJT-X lib/crc10.cpp, crc13.cpp, crc14.cpp */
#include <stdbool.h>
static unsigned int aug_crc(unsigned char const *data, int length, int bits, unsigned int poly)
{
  unsigned int rem = 0, maske = (1u << bits) - 1u;
  for (int i = 0; i < length; ++i)
    for (int b = 7; b >= 0; --b) {
      unsigned int top = (rem >> (bits - 1)) & 1u;
      rem = ((rem << 1) | ((data[i] >> b) & 1u)) & maske;
      if (top) rem ^= poly;
    }
  return rem;
}
short crc14(unsigned char const *d, int n) { return (short)aug_crc(d, n, 14, 0x2757u); }
bool crc14_check(unsigned char const *d, int n) { return aug_crc(d, n, 14, 0x2757u) == 0; }
short crc13(unsigned char const *d, int n) { return (short)aug_crc(d, n, 13, 0x15D7u); }
bool crc13_check(unsigned char const *d, int n) { return aug_crc(d, n, 13, 0x15D7u) == 0; }
short crc10(unsigned char const *d, int n) { return (short)aug_crc(d, n, 10, 0x08Fu); }
bool crc10_check(unsigned char const *d, int n) { return aug_crc(d, n, 10, 0x08Fu) == 0; }
