# Rust, C and C++ boundaries

Use for compiled services, local libraries, native add-ons and shared foreign interfaces. Match target, ABI, enabled features, build configuration and dependency provenance. Inspect documented invariants and existing authorized test, sanitizer and static analysis records. Do not build or run inspected code, launch fuzzing or construct exploit inputs during the [security review](../SKILL.md#evidence-and-authority).

| # | Control | Review | Evidence to verify |
| --- | --- | --- | --- |
| 1 | Interface contract | Map Rust safe wrappers, C headers, C++ public functions, caller responsibilities and untrusted inputs. | Each exported operation identifies bounds, ownership, permitted state and failure behavior. |
| 2 | Unsafe scope | Review Rust `unsafe` blocks, pointer operations and C or C++ casts against documented preconditions. | Callers or checked wrappers establish every precondition. A comment alone cannot establish safety. |
| 3 | Lengths | Compare byte and element counts, arithmetic, signed conversions and allocation limits for each target. | Current boundary tests reject unrepresentable sizes before allocation or access. |
| 4 | Memory access | Check valid ranges, alignment, initialized bytes, array views and buffer spans across reads and writes. | Supported analyzer evidence and reviewed bounds cover the actual code path and build. |
| 5 | Ownership | Trace moves, borrowing, raw pointer escape, release functions, allocator compatibility and shared ownership. | All success, error and cancellation paths have a clear owner and correct release behavior. |
| 6 | Lifetimes | Review returned references, temporary storage, callback captures and async handles. | Data remains valid until the final permitted consumer, including on early return or cancellation. |
| 7 | Foreign calls | Check Rust FFI and native ABI, layout, nullable values, calling convention, string termination and error conversion. | Both sides agree on sizes and lifetimes. Failure does not unwind across an unsupported boundary. |
| 8 | Concurrency | Inspect thread safety, aliasing, synchronization, atomic visibility, lock ordering and ownership across workers. | Relevant concurrency evidence covers simultaneous use and cancellation without stale privileged state. |
| 9 | Parsers | Trace format validation, decoding limits, recursion, decompression and partial reads. | Invalid or oversized data fails within policy before a persistent effect or uncontrolled allocation. |
| 10 | Resource authority | Inspect paths, descriptor inheritance, handle ownership, allowed environment variables and privileges. | Restricted file or system operations are denied and no sensitive handles escape. |
| 11 | Sensitive data | Review diagnostic output, crash reporting, temporary buffers, credential lifetime and platform storage. | Approved traces and crash policy exclude restricted content. Retention matches the product rules. |
| 12 | Error propagation | Check status codes, Rust `Result`, exception paths, panic handling and cleanup after partial work. | Failure reaches the caller without stale output, leaks of sensitive data or a partial protected write. |
| 13 | Build and dependencies | Compare Cargo features, lockfile, build scripts, native libraries, compiler and linker hardening with the target. | Reports match shipped architecture, flags, linked dependencies and production feature set. |
| 14 | Evidence scope | Inspect existing static analysis, sanitizer and regression reports for target, instrumentation, exclusions and completion. | Record exactly which paths were covered. A clean report for a different target leaves this result open. |

## Correction and recheck

A safe language boundary still needs evidence for a linked native library. If the report excludes that target, keep the native check `NOT_RUN` even when the wrapper tests passed.

For a confirmed interface ownership defect, agree a single allocation and release contract across the boundary. Require matching target evidence for successful calls, errors and cancellation, including the linked native implementation.

Consult the [Rustonomicon](https://doc.rust-lang.org/nomicon/working-with-unsafe.html) and [C++ Core Guidelines](https://isocpp.github.io/CppCoreGuidelines/CppCoreGuidelines).
