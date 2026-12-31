#include "chenying.hpp"
#include <iostream>

int main() {
    chenying::RGBLayer kernel{};
    for (int c=0;c<3;c++) {
        kernel[36*c+4]=-1;
        kernel[81+c]=1;
    }
    chenying::export_model(std::cout,"negative",1,{kernel});
}
