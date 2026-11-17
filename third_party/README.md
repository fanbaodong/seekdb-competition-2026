# Vendored dependency

`nlohmann/json.hpp`: nlohmann/json **v3.11.3**, MIT license (included).
Source: https://github.com/nlohmann/json/blob/v3.11.3/single_include/nlohmann/json.hpp
Upstream SHA-256: `9bea4c8066ef4a1c206b2be5a36302f8926f7fdc6087af5d20b417d0cf103ea6`

Used only for JSON serialization/parsing. Storage, SQL execution, vector search,
transactions and recovery are implemented in the project core. No runtime network
or package installation is required.

Local patch: the SAX DOM callback parser passes a completed string token to
`handle_value` with `std::move(val)` instead of copying it. This is the single
source change from the upstream file. Tokenization, UTF-8 validation, callback
ordering, duplicate-key checks, number handling and strict trailing-input checks
are unchanged. The token is no longer needed after insertion into the DOM.
Patched file SHA-256:
`a781346602939d8c1baddb3b3c5f19cd52151dc56b8115e9679ac0d486d8129b`.

fast_float v8.3.3 is vendored under `fast_float/`, pinned to upstream commit
`dbeabeeb3e6791cb96994c2a7a084c36e62ccfb2`. It is used under the MIT license
included in `fast_float/LICENSE-MIT`. Only the existing normal decimal-to-double
vector parsing path uses it; fallback parsing and float32 storage are unchanged.
Upstream: https://github.com/fastfloat/fast_float
