#pragma once

#ifdef ENABLE_RVR_V3_TEST_BRIDGE

#include <cstdint>
#include <string>
#include <vector>

namespace rvr_v3 {

class TestBridge {
public:
    bool startLoopback(std::uint16_t port, const std::string& token);
    void stop();
    bool isRunning() const;

private:
    void clearToken();
    void resetInactiveState();

    std::uint16_t port_ = 0;
    std::vector<char> token_;
    bool running_ = false;
};

}  // namespace rvr_v3

#endif  // ENABLE_RVR_V3_TEST_BRIDGE
