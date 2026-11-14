FROM gcc:13-bookworm@sha256:d47e63a2a4621ff4da4e0825bfe8c52c2e65e957333d7878e5c3a6eee2cd525e AS build
WORKDIR /src
COPY src/ src/
COPY tools/ tools/
COPY tests/ tests/
COPY third_party/ third_party/
RUN mkdir /out && \
    g++ -std=c++17 -O3 -DNDEBUG -Wall -Wextra -Wpedantic -Isrc -c src/engine.cpp -o /out/engine.o && \
    g++ -std=c++17 -O3 -DNDEBUG -Wall -Wextra -Wpedantic -Isrc -c src/parser.cpp -o /out/parser.o && \
    g++ -std=c++17 -O3 -DNDEBUG -Isrc -Ithird_party tools/stdio_runner.cpp /out/engine.o /out/parser.o -static-libstdc++ -static-libgcc -o /out/minivectordb && \
    g++ -std=c++17 -O3 -DNDEBUG -Isrc tools/local_runner.cpp /out/engine.o /out/parser.o -static-libstdc++ -static-libgcc -o /out/minivectordb-local && \
    g++ -std=c++17 -O3 -DNDEBUG -Isrc tests/core_tests.cpp /out/engine.o /out/parser.o -static-libstdc++ -static-libgcc -o /out/core_tests && \
    g++ -std=c++17 -O3 -DNDEBUG -Isrc tests/benchmark.cpp /out/engine.o /out/parser.o -static-libstdc++ -static-libgcc -o /out/core_benchmark && \
    g++ -std=c++17 -O3 -DNDEBUG -Isrc tests/resource_test.cpp /out/engine.o /out/parser.o -static-libstdc++ -static-libgcc -o /out/resource_test && \
    g++ -std=c++17 -O3 -Isrc tests/parser_tests.cpp /out/parser.o -static-libstdc++ -static-libgcc -o /out/parser_tests && \
    g++ -std=c++17 -O3 -DNDEBUG -Isrc tests/query_regression.cpp -static-libstdc++ -static-libgcc -o /out/query_regression

RUN g++ -std=c++17 -O3 -DNDEBUG -Isrc tests/grouped_topk_regression.cpp /out/engine.o /out/parser.o -static-libstdc++ -static-libgcc -o /out/grouped_topk_regression
RUN g++ -std=c++17 -O3 -DNDEBUG -Isrc tests/dense_index_regression.cpp -static-libstdc++ -static-libgcc -o /out/dense_index_regression

FROM debian:bookworm-slim@sha256:734a72b3d6142a71993b4bc580ca01d8ca687f77a2c422d96a961d3376b179bc
COPY --from=build /out/minivectordb /out/minivectordb-local /out/core_tests /out/core_benchmark /out/resource_test /out/parser_tests /out/query_regression /usr/local/bin/
COPY --from=build /out/grouped_topk_regression /out/dense_index_regression /usr/local/bin/
WORKDIR /data
ENTRYPOINT ["/usr/local/bin/minivectordb"]
CMD []
