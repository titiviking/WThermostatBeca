#ifndef W_LEGACY_LAYOUT_H
#define W_LEGACY_LAYOUT_H

#include <stdint.h>

// jressel01's 1.20.beta1-jrs, and titiviking's 1.20 built on it, widened the
// Wi-Fi password from 32 to 64 bytes but kept network flag 0x64. Every later
// field therefore sits 32 bytes further than in fashberg firmware with the
// same flag. The four-byte MQTT port always holds digits (default 1883), so
// its position identifies the layout. The fashberg position wins a tie.
class WLegacyLayout {
public:
    static constexpr int PortAddress = 2 + 16 + 32 + 32 + 1 + 32;
    static constexpr int WidePortAddress = PortAddress + 32;

    template <class Read>
    static bool hasWidePassword(Read read) {
        return !isPort(read, PortAddress) && isPort(read, WidePortAddress);
    }

private:
    template <class Read>
    static bool isPort(Read read, int address) {
        int digits = 0;
        for (; digits < 4; ++digits) {
            const uint8_t c = static_cast<uint8_t>(read(address + digits));
            if (!c) break;
            if (c < '0' || c > '9') return false;
        }
        return digits > 0;
    }
};

#endif
