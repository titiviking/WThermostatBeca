#pragma once

#include <math.h>
#include <stdint.h>

// Room sensor calibration. The panel owns the sensor and the relay, so the
// ESP converts at the serial boundary: user = panel + offset. Values the panel
// compares with its own sensor (manual setpoint, weekly program) are sent as
// panel = user - offset, so it really heats to the corrected temperature.
//
// The offset is a whole number of wire steps (0.5 °C on most panels). A finer
// value could be displayed but never sent, and a target would come back changed.
struct WCalibration {
    static constexpr int LimitTenths = 50;  // +-5.0 °C

    // `scale` is the number of wire steps per °C: 1, 2 or 10.
    static double toUser(int32_t raw, int offset, double scale) { return (raw + offset) / scale; }
    static int32_t toPanel(double user, int offset, double scale) {
        return static_cast<int32_t>(lround(user * scale)) - offset;
    }

    // False for a value outside the range or between two wire steps.
    static bool parse(double degrees, double scale, int& steps) {
        if (!(fabs(degrees) * 10 <= LimitTenths + 0.001)) return false;  // Also rejects NaN.
        const double exact = degrees * scale;
        if (fabs(exact - round(exact)) >= 0.001) return false;
        steps = static_cast<int>(lround(exact));
        return true;
    }

    // One reserved 32-bit word: a tag, then tenths of a degree with a bias.
    // Erased flash and any other content mean "no calibration".
    static uint32_t encode(int steps, double scale) {
        return steps ? Tag | static_cast<uint32_t>(lround(steps * 10 / scale) + 128) : UINT32_MAX;
    }
    // Same order as encode(). NOLINTNEXTLINE(bugprone-easily-swappable-parameters)
    static int decode(uint32_t stored, double scale) {
        if ((stored & 0xFFFFFF00UL) != Tag) return 0;
        const int tenths = static_cast<int>(stored & 0xFFU) - 128;
        if (tenths < -LimitTenths || tenths > LimitTenths) return 0;
        // A changed precision setting can leave a value between two steps.
        return static_cast<int>(lround(tenths * scale / 10));
    }

    static int32_t clamp(int32_t raw, int32_t low, int32_t high) {
        return raw < low ? low : (raw > high ? high : raw);
    }

private:
    static constexpr uint32_t Tag = 0x54434100UL;  // "TCA"
};
