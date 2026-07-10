#include "TestBridge.h"

#ifdef ENABLE_RVR_V3_TEST_BRIDGE

#include <algorithm>

namespace rvr_v3 {

bool TestBridge::startLoopback(std::uint16_t port, const std::string& token) {
    resetInactiveState();

    if (token.empty()) {
        return false;
    }

    token_.assign(token.begin(), token.end());
    (void)port;
    resetInactiveState();

    return false;
}

void TestBridge::stop() {
    resetInactiveState();
}

bool TestBridge::isRunning() const {
    return running_;
}

void TestBridge::clearToken() {
    std::fill(token_.begin(), token_.end(), '\0');
    for (char& value : token_) {
        volatile char* scrub = &value;
        *scrub = '\0';
    }
    token_.clear();
}

void TestBridge::resetInactiveState() {
    clearToken();
    port_ = 0;
    running_ = false;
}

}  // namespace rvr_v3

#endif  // ENABLE_RVR_V3_TEST_BRIDGE
