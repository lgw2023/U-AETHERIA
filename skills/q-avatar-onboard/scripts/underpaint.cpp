// Adapt the locked rigpack entry point to two RGBA files and an output.
#define main rigpack_main
#include "art.cpp"
#undef main

int main(int argc, char **argv) {
    if (argc != 6) return 2;
    W = std::stoi(argv[1]);
    H = std::stoi(argv[2]);
    Img face, selection;
    face.read(argv[3]);
    selection.read(argv[4]);
    std::vector<unsigned char> alpha;
    for (const auto &pixel : selection.p) alpha.push_back(pixel[3]);
    skin(face, alpha);
    face.save(argv[5]);
}
