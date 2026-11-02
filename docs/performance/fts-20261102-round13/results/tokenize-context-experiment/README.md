# C3: character-local DAT code lookup (isolated experiment)

Prepared 2026-11-02. NOT applied to the repository or submitted. No performance claim.

## Dependency and scope

- Baseline: round12 `16be02581d3976a7c4874b4244407e3eac44bea7`, plus C2's `dat-reader-inline.patch`.
- Parent's C2 CRC hash change is compatible: this patch does not change `ob_ft_dat_dict.cpp` or the hash function. Its DAT header base is the pure-inline version supplied under `tokenize-experiment`.
- Eight implementation files and two focused regression files. `inline-base` contains the pre-patch text needed for review; the source manifest binds base and candidate bytes. Production tree unchanged by this agent.

## Behavior

`ObIKCJKProcessor::do_process` constructs one `DictionaryCharLookup` on the stack for the current immutable character. Its address is forwarded through existing `match` / `match_with_hit` methods using a default-null optional parameter. Both real ObIFTDict implementations (Range and Cache) forward the parameter. Other callers retain their original uncached behavior.

A context stores at most four DAT identities, each with that input character's code or OB_ENTRY_NOT_EXIST. Different DATs cannot share codes. Full capacity, unrelated pointer/length views, null input/owner, and empty strings use the original lookup. Other error codes are never cached. Byte encoding and equality are still decided by the original character map; no Unicode normalization/decoding is added.

The immutable character view is valid only for this do_process call, and the context is destroyed before the next character. There is no mutable dictionary field, thread-local cache, cross-document/query token cache, retained token result, or unbounded allocation. This is necessary because ObIKSharedDicts shares dictionary wrappers across sessions.

## Tests prepared and evidence

- `test_dictionary_char_lookup.cpp` includes the actual new production header. It tests same-DAT repeated active-prefix lookups, different codes and missing codes in distinct DAT identities, transient-error retry, four-entry overflow fallback, view isolation, subsequent character contexts, opaque malformed bytes, null input, and eight threads running 16000 independent contexts against shared immutable owner identities.
- The header test compiled with g++ C++17 -O2 -Wall -Wextra -Werror -UNDEBUG -pthread and passed. `context-unit.log` preserves output, including a Windows/WSL stderr encoding artifact. No full C3 database build or ASan/UBSan run has occurred.
- `test_dictionary_char_context.py` builds focused SQL inputs from the actual main dictionary and the real 50000-word first-character range split. Its prefix trace is only an input witness; SQL expected results must be recorded on the unchanged binary. Dry-run found five witnesses with repeated same-range character lookup and four with different ranges in one character step. See `input-witnesses.json`.
- The SQL test exercises smart/max_word, binary/general-ci collation, long repeated-prefix text, non-BMP characters, NUL, malformed conversion inputs, and NULL. It records exact original JSON/error outcomes, then runs eight concurrent connections and checks every result against the serial outputs. On the candidate pass `--reference` to compare unchanged-binary output exactly. No expected output is fabricated.
- SQL database, production CJK/range/reader forwarding, and full build remain UNVERIFIED. Root will schedule baseline recording and candidate testing separately from performance measurements.

## Timing interference disclosure

The g++ header test completed at 2026-11-02 10:52:09 Asia/Shanghai; the successful tool call lasted 6.76 seconds. An earlier invocation ran within the conservative interval 10:50:08–10:52:09 but its Windows output wrapper failed decoding WSL stderr. Windows corpus dry-run completed at 10:55:37, lasting 1.70 seconds. These overlapped the parent's C2 timing window and were immediately reported. Do not use an affected timing run as uncontaminated evidence. No further compilation or test runs were started after the parent requested exclusive timing.

## Remaining risk / go-no-go

Additional context probing and a larger stack frame may outweigh avoided hashes for short prefixes; only an isolated A/B measurement can establish value. Re-run the existing full dictionary catalog and streaming/concurrent regressions after any C3 application. If the cost outweighs the benefit, retain this as a rejected experiment rather than mixing it into delivery.
