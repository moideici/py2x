#include <windows.h>
#include <iostream>

void wait_indefinitely() {
    Sleep(INFINITE);
}

int main() {
    std::cout << "before\n";
    auto pid = GetCurrentProcessId();
    std::cout << "pid-valid=" << (pid > 0) << "\n";
    Sleep(1);
    std::cout << "after\n";
    return 0;
}
