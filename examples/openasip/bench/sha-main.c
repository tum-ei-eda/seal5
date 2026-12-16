void initialise_benchmark(void);
int benchmark(void);
int verify_benchmark(int);
void exit(int code) { __builtin_trap(); }
int main(void) {
    initialise_benchmark();
    return !verify_benchmark(benchmark());
}
