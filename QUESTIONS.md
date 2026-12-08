# Benchmark questions: 100 X posts for @latentlambda

Publish in reading order. Finish the container series before opening the syntax series. Each blockquote is standalone post copy. Posts 003–005 report measured Rust results. The other drafts pose experiments and make no claim about who wins.

For a result post, answer the opening question in the first line, give the measured values and workload in the next, then explain what you would choose under those conditions. Attach the figure and put the replay command and raw samples in a reply. A follow-up earns a standalone post when a different condition changes the decision.

## Containers across C, C++, Rust, and Python

Posts 001–030. For a cross-language comparison, show one panel per language. Compare scan and index within each panel before comparing runtimes across panels. Label the actual container, runtime or compiler, input representation, key count, and hit rate. C needs a named hash-table implementation. Use separate charts for building and probing.

### 001. Scan or build a set for 128 IDs: at what batch size?

> You have 128 allowed IDs and one batch of events to filter. Scan the IDs or build a set? I’d test both in C, C++, Rust, and Python, charging each implementation for building its index. At what batch size would you switch?

### 002. Lookup time vs whole-CLI time

> Does the cost of looking up an ID explain the cost of running the whole filter? Feed identical bytes to four CLIs, then time just the lookups inside each one. Those two clocks answer different deployment questions.

### 003. Rust: sorted Vec vs HashSet lookup at 8,192 keys (measured)

> With 8,192 integer keys in Rust, binary search on a sorted Vec took 12.5 ns/query. HashSet took 14.6. Both indexes were ready. That’s the median of 15 runs at 50% hits on one machine. Which would you choose if the index had to be rebuilt for every request?

### 004. Rust: index build cost at 8,192 keys (measured)

> What did those Rust indexes cost to build? For 8,192 keys, copying and sorting took 115 µs. Building the HashSet took 129 µs. Medians of 15 runs, with input decoding already done. Those costs belong in the budget for a one-shot command.

### 005. Rust: how far a linear scan stretches (measured)

> How far can you stretch a linear scan? In the Rust runs, scanning 8 keys took 9.6 ns/query. At 128 it took 15.0. At 8,192 it took 426.9. Half the queries hit. What’s the actual allowlist size in the code you’re optimizing?

### 006. Python: list vs set at 0, 50 and 100% hits

> If almost every lookup misses, would you still use a list? Compare list and set membership in Python at 0%, 50%, and 100% hits. Keep the keys and query count fixed. A miss makes the list examine every element.

### 007. C: hot ID first vs last in the array

> If half your requests ask for the same ID, is a hash table still worth building? Put the hot ID first, then last, in a C array. Replay exactly the same queries. How much can placement alone change the answer?

### 008. Bitmap vs hash set memory by density

> You need membership for integer IDs between 0 and a million. At what density does a bitmap use less memory than a hash set? I’d plot bytes per stored key alongside lookup time. A fast answer that exhausts your memory budget is hard to use.

### 009. C++: sorted vector vs std::map for range queries

> A C++ service loads its keys once and spends the day answering range queries. Would you choose a sorted vector or std::map? Return the same ranges from both. The important number is time to deliver every matching key, including iteration.

### 010. Rust: BTreeSet vs sorted Vec under updates

> Your Rust service inserts new keys between reads. At what update rate does BTreeSet beat maintaining a sorted Vec? Replay the same mixed trace in both. A read-only benchmark can’t price the work of keeping the vector sorted.

### 011. C++: exact, oversized or default hash capacity

> Would you reserve space for a million keys if you often receive only ten thousand? Compare exact, oversized, and default capacity in a C++ hash table. Measure build time and peak bytes. Which estimate can you afford to get wrong?

### 012. Python: churned set vs fresh set

> Deleting half the entries leaves the same logical set. Does it leave the same lookup cost? In Python, compare a churned set with a fresh set containing exactly the surviving keys. Include rebuild time before recommending a periodic rebuild.

### 013. C: open addressing cost as the table fills

> In C, how much does open-addressed hash lookup cost as the table fills? Fix the keys and hash function, change capacity, and count probes for hits and misses. Which load factor would you choose under a memory cap?

### 014. Python: deque vs list.pop(0) sliding window

> A sliding window drops one item and appends one item per event. When does Python’s deque pull ahead of list.pop(0)? Sweep window length and report time per event. A queue with four items and one with forty thousand deserve separate answers.

### 015. C: ring buffer vs linked bounded queue

> For a bounded queue in C, would you use a ring buffer or linked nodes? Give both the same capacity and full-queue policy. Measure steady-state enqueue/dequeue time and allocation count under the same burst trace.

### 016. C++: deque vs vector with large records

> Is the choice between C++ deque and vector different if records are large? Append the same records, then scan them all. Vary record size and show growth time beside scan time. Which phase dominates your actual job?

### 017. Python: list of ints vs packed array

> A Python pipeline holds ten million 32-bit IDs. Would you keep a list of ints or an array of packed integers? Measure retained memory and the time for the operation you actually need. A smaller representation can still charge you on access.

### 018. Python: reused vs fresh query strings

> For string keys, how much lookup time goes into the first hash? In Python, compare repeated queries with the same string objects against equal, freshly created query strings. Time construction separately. Which pattern matches your parser?

### 019. Rust: string keys vs interned integer keys

> When do interned integer IDs pay for themselves? Compare a Rust map keyed by strings with an interner plus an integer-keyed map. Include the first conversion and sweep key reuse. How many downstream operations recover the setup cost?

### 020. Python: size-20 heap vs sort everything

> Need the 20 largest scores from a stream? Compare a size-20 heap with collecting and sorting everything in Python. Require the same output order and tie policy. Measure peak memory alongside time to the final answer.

### 021. Histogram: array vs dictionary by ID range

> When IDs fall in a known range, should a histogram use an array or a dictionary? Fix event count and stretch the ID range. Include zero-initializing the array. Where does the cost of untouched entries overtake hashing?

### 022. Python: dict.fromkeys vs seen set for ordered dedup

> You need to deduplicate IDs while preserving first-seen order. In Python, compare dict.fromkeys with a seen set plus an output list. Sweep the duplicate rate and check the entire output sequence. Which uses less peak memory?

### 023. C++: merge vs hash set intersection

> Two sorted allowlists need an intersection. Should C++ merge the ranges or build a hash set and probe it? Vary their size ratio, require sorted output from both, and include construction. Does the recommendation survive a 100-to-1 size mismatch?

### 024. C++: inline vs pointer map values

> A map returns 64-byte records, but callers usually read one field. Should values live inline or behind a pointer? In C++, compare lookup plus field access at equal key counts. Include allocations and resident bytes in the decision.

### 025. Graph: bit matrix vs adjacency lists

> On a mostly empty graph, how dense must connectivity get before a bit matrix beats adjacency lists for edge-existence queries? Fix vertex count, vary density, and measure both query time and memory. Would the matrix fit on your machine?

### 026. Rust: `Vec<Vec<u32>>` vs compressed sparse row

> A Rust graph is built once and traversed many times. When does converting `Vec<Vec<u32>>` to compressed sparse row pay back? Plot total time by traversal count and include the conversion. One traversal may give a different answer from a hundred.

### 027. Sorting a batch of lookups first

> Can sorting a batch of lookups make the entire batch faster? Probe the same sorted index in request order and key order. Charge for sorting requests and restoring output order. At what batch size does the extra work pay off?

### 028. Cache: exact LRU vs FIFO at 90% hits

> Suppose 90% of your cache reads hit. Is maintaining exact LRU order worth its cost? Compare LRU with FIFO at the same capacity on a replayable trace. Report backend requests as well as bookkeeping time. Which policy saves total work?

### 029. Python list vs packed buffer into native code

> If a container crosses a language boundary, who pays for the copy? Pass a Python list and a packed buffer to the same native integer kernel. Measure conversion, execution, and return separately. Which input should the API accept?

### 030. How many unique IDs fit in 256 MiB

> Your memory budget is 256 MiB. How many unique IDs can each implementation actually index? Compare a named C hash table, C++ unordered_set, Rust HashSet, and Python set in fresh processes. Report runtime baseline, peak memory, and key representation.

## Syntax and the work it selects

Posts 031–050. Show the two smallest equivalent code snippets above a paired timing chart. State the language version and build flags. Where semantics differ, identify the cost being purchased, such as ownership, bounds guarantees, or error handling. If timings agree within measurement noise, say so.

### 031. Rust: iterator chain vs for loop

> Does writing a Rust filter as iter().filter().count() change its cost versus a for loop? Use the same slice and predicate, compile both in release mode, and inspect the hot loop. Would you change the clearer version for the measured difference?

### 032. Python: comprehension vs append loop

> In Python, should you use a list comprehension or append in a loop to build the same list? Match the expression and input, record the interpreter version, and sweep length. How much does the spelling matter at your usual batch size?

### 033. Python: sum over generator vs list

> Need only the sum of the matching values? Compare Python sum over a generator with sum over a temporary list. Verify the same result and plot peak memory beside runtime. Which version fits the largest input you expect?

### 034. C++: auto vs const auto& in range-for

> In C++, does a range-for over records copy more than you intended? Compare auto x with const auto& x for read-only access to strings. Count copies and measure time. What changes when every string fits inline?

### 035. C: array indexing vs pointer iteration

> Does array indexing versus pointer iteration change a C loop after optimization? Give both loops the same aliasing assumptions. Check the assembly and throughput. If they compile identically, which version is easier to audit?

### 036. Rust: Option combinators vs explicit match

> For a Rust parser, is chaining Option combinators as cheap as an explicit match? Implement the same early exits and replay valid and missing-field records. Check the generated code before crediting either spelling.

### 037. Python: catch KeyError vs check first

> Should a Python parser catch KeyError or check membership first? Sweep the missing-key fraction with equivalent defaults. The exception path and the extra lookup happen at different frequencies. Where does the choice change?

### 038. C++: exceptions vs error values

> In C++, when does throwing on parse failure become expensive enough to favor returning an error value? Sweep malformed-record frequency and preserve identical validation and cleanup. Which version fits the error rate you actually observe?

### 039. Python: bytes slices vs memoryview

> Python slices look lightweight. What happens when a parser takes thousands of overlapping byte slices? Compare bytes slicing and memoryview slicing through the final checksum. How much copying does the shorter expression hide?

### 040. Rust: owned vs borrowed tokens

> Rust’s clone() looks the same on a u64 and a String. In a real parser, how much time goes to cloning the token text? Compare owned and borrowed tokens while the input stays alive. Measure allocations as token length grows.

### 041. C++: virtual vs static dispatch

> How much does a virtual call matter in a C++ inner loop? Compare virtual and statically dispatched methods doing the same work. Increase work per call and inspect whether the compiler devirtualized it. When does the choice become irrelevant?

### 042. Rust: enum match vs trait object

> In Rust, does matching an enum outperform calling a trait object for mixed record types? Replay predictable and shuffled type sequences with the same payloads. Measure code size too. Would the answer change for a larger set of types?

### 043. C: switch vs function-pointer table

> A C decoder chooses an operation for each opcode. Does switch beat a function-pointer table? Keep handlers identical and vary opcode predictability. Which dispatch cost survives when each handler does real work?

### 044. Python: keyword vs positional arguments

> How much does Python keyword argument syntax cost in a tiny hot call? Call the same function positionally and by keyword, then increase its workload. At what point does that difference disappear into the work of the function?

### 045. Python: str.join vs concatenation

> In Python, is joining fragments worth the temporary list? Compare str.join and repeated concatenation for the same output on a named interpreter. Sweep fragment count and size. What’s the cost at the lengths your logger writes?

### 046. C++: emplace_back vs push_back

> Does C++ emplace_back save a move in your actual construction pattern? Compare direct construction from arguments and pushing a ready-made object. Count constructor calls with reserved capacity, then time an uninstrumented build.

### 047. Rust: indexing two slices vs zip

> In Rust, does indexing two slices prevent optimizations that zip enables? Use equal lengths, identical arithmetic, and matching validation. Inspect bounds checks and measure the release builds. Which source would you keep?

### 048. C: does restrict help this loop?

> In C, does adding restrict help this numerical loop? Benchmark valid nonoverlapping buffers and inspect vectorization. What improvement would justify adding a stronger caller contract to the API?

### 049. Python: short-circuit predicate order

> Should a Python boolean test call an expensive predicate first? Compare two short-circuit orders with the same side-effect-free predicates and vary selectivity. Count calls as well as time. Which ordering suits the observed data?

### 050. NumPy: temporaries vs preallocated output

> Can a one-line NumPy expression allocate enough temporary storage to dominate runtime? Compare equivalent expressions with preallocated outputs at the same dtype. Show peak bytes and elapsed time as arrays outgrow cache.

## Memory and numerical kernels

Posts 051–070. For a workload sweep, put the changed parameter on the horizontal axis. For an accuracy or memory tradeoff, give the second metric its own axis in an adjacent panel. Mark the tested range where the recommendation changes.

### 051. Matrix traversal: rows vs columns

> How large does a matrix need to be before traversal order matters? Sum the same row-major array by rows and by columns. Sweep dimensions and use a checksum. At which size would you change the loop order in production?

### 052. Array of structs vs separate arrays

> A particle simulation updates only positions. Should positions and velocities share a struct? Compare array-of-structs with separate arrays, then add a kernel that uses every field. Which layout wins across the actual mix of kernels?

### 053. Copy scattered records into one buffer?

> Can copying scattered records into one contiguous buffer pay for itself? Time packing once and sweeping the records repeatedly. At how many passes does total elapsed time favor the copy?

### 054. Pointer chain vs sequential scan

> How much does dependent memory access cost? Compare walking a randomized pointer chain with scanning the same number of elements sequentially. Sweep the working set. Where does the gap become large enough to redesign the representation?

### 055. Padding two hot counters

> Will padding two hot counters speed up concurrent writers? Pin workers where possible, hold atomic ordering fixed, and compare adjacent versus separated counters. What throughput buys the extra cache-line space?

### 056. Reusable scratch buffer per worker

> Should a service keep a reusable scratch buffer for every worker? Replay realistic message sizes with reuse and fresh allocation. Measure both throughput and memory retained after a large message. How expensive is that rare peak?

### 057. Reordering struct fields to save 8 bytes

> A struct saves eight bytes after its fields are reordered. Does that improve a real scan? Keep field values and computation fixed, then sweep record count. How many records fit in cache before and after the change?

### 058. Explicit prefetch for a known gather

> Can prefetching help a gather whose indices are known ahead of time? Sweep prefetch distance and compare with no explicit prefetch. Does the advantage survive on a second index distribution?

### 059. BLAS vs a compiled dot-product loop

> At what vector length does calling BLAS beat your compiled dot-product loop? Fix precision and thread count, validate the result, and include call overhead. Which path would you choose for the tiny vectors your application actually sends?

### 060. Compensated summation: error per millisecond

> How much floating-point error does compensated summation remove per extra millisecond? Use cancellation-heavy inputs and a higher-precision reference. Plot error against runtime. Which method reaches the tolerance your analysis needs?

### 061. Materialize a transpose or use a strided view?

> When is it worth materializing a matrix transpose? Time one copy plus repeated contiguous operations against operations on the strided view. How many uses pay for the copy on a rectangular matrix?

### 062. Sparse vs dense matrix-vector multiply

> At what density should a sparse matrix become dense for matrix-vector multiplication? Hold shape and precision fixed and test both random and banded nonzeros. Does density alone predict which representation to choose?

### 063. Reuse a factorization across solves

> How many right-hand sides justify keeping a factorization? Compare repeated solves with one factorization plus triangular solves. Check residuals and include factor storage. What does the reusable solve buy on the second call?

### 064. float32 vs float64 at the same residual

> Is float32 really faster if both solvers must hit the same residual? Track iterations, runtime, and failed convergence across a range of condition numbers. Which inputs make the cheaper arithmetic more expensive overall?

### 065. Mixed precision with iterative refinement

> When does iterative refinement recover enough accuracy to justify mixed precision? Compare end-to-end solve time at a fixed error target and check against a higher-precision reference. Where does refinement stop helping?

### 066. Batched calls for tiny matrix products

> Tiny matrix products spend time getting into the library. At what batch size does a batched call pay off? Keep shapes and threads fixed, include input packing, and report time per completed product.

### 067. CPU threads by matrix shape

> Which matrix shapes benefit from extra CPU threads? Keep the element count fixed and vary the aspect ratio. Plot runtime by shape and thread count. Does the best setting for a square matrix travel to a tall, thin one?

### 068. C: fusing two array passes

> Can fusing two array passes save bandwidth without changing the numerical answer? Compare separate and fused C loops at matching precision. Validate rounding-sensitive cases and measure bytes moved. When is one pass worth the rewrite?

### 069. Truncated vs full SVD for the top five values

> If only the top five singular values matter, when should you stop computing the full decomposition? Compare truncated and full methods at the same accuracy target. Include setup time. Which shapes make approximation worth considering?

### 070. When a GPU earns back the bus trip

> When does a GPU earn back the trip across the bus? Sweep workload size for one matrix operation and synchronize before stopping the timer. Show kernel time and end-to-end time. At what size would you actually offload it?

## Runtime, I/O and concurrency

Posts 071–085. Pair throughput with the cost the caller feels, such as tail latency, peak memory, or time to recover. State the arrival pattern, cache state, and what counts as completed work when relevant.

### 071. Python to Rust: elements per call

> How large should a Python batch be before crossing into Rust? Keep total elements and the native kernel fixed, vary elements per call, and include conversion. Where is the smallest batch that reaches near-peak throughput?

### 072. Python process pool for millisecond tasks

> Does a process pool help if each Python task takes only a few milliseconds? Sweep chunk size at fixed total work. Measure a cold pool and an already-running pool. Which number matches the way you deploy it?

### 073. Parse integers straight from bytes

> When is parsing integers straight from bytes worth the extra parser code? Compare equivalent validation against decoding text first. Vary record length and include malformed inputs. How much time is actually spent decoding?

### 074. Binary vs text file read twice

> Would a binary file pay for itself if you read it only twice? Convert a text dataset once, read both formats repeatedly, and validate identical records. Where does cumulative time cross after including the conversion?

### 075. Compressed vs raw file load time

> Can a compressed file load faster than its raw equivalent? Read the same records under a stated storage and cache condition. Time reading plus decompression. Does changing compression level alter the answer for this device?

### 076. mmap vs buffered reads for 1% of a file

> Does mmap help when a tool reads only 1% of a file? Compare a mapped reader and buffered reads for the same byte ranges and order. Measure page faults and latency. Does your access pattern touch fewer pages than you think?

### 077. Group commit interval vs p99 acknowledgment

> A log writer acknowledges records after syncing. How much latency can group commit save? Hold the acknowledgment guarantee fixed and vary the group interval. Show throughput beside p99 acknowledgment time. Which interval meets the deadline?

### 078. A million tiny files vs one indexed archive

> Should you pack a million tiny files into one indexed archive? Match payloads and replay the same random reads. Include index construction for a one-shot job. How many reads make the new layout useful?

### 079. Columnar reader skipping unused fields

> When should a columnar reader skip unused fields? Vary the fraction of columns requested while holding output values and filter fixed. Plot decoded bytes and time. Does the format actually avoid reading the unselected data?

### 080. Worker pool vs serial loop by task size

> At what task size does a worker pool beat a serial loop? Keep total work fixed, vary work per task, and include scheduling. What is the smallest task you would submit individually?

### 081. Work stealing with a few long jobs

> Does work stealing help when a few jobs take much longer than the rest? Replay the same uneven jobs with static assignment and stealing. Measure makespan and worker idle time. Who ends up waiting for whom?

### 082. Queue capacity as a burst buffer

> How much queue space buys you a useful burst buffer? Replay timestamped arrivals at fixed consumer speed. Measure queue delay, drops, and memory. Which capacity meets both the drop budget and the latency target?

### 083. When sharding a mutex stops helping

> When does splitting a mutex into shards stop helping? Replay uniform keys and hot-key traffic at the same offered load. Measure throughput and tail latency. Can one hot shard erase the benefit?

### 084. Read-write lock at 95% reads

> Would a read-write lock help a service that is 95% reads? Change the time spent inside the critical section and measure writer wait times too. How much parallel reading is available before writers start to suffer?

### 085. Local counter flush frequency vs lag

> When should workers publish local counters to a global total? Vary flush frequency and record throughput plus maximum visibility lag. What update interval meets a monitoring dashboard’s freshness requirement?

## End-to-end systems and measurement

Posts 086–100. For a deployment decision, show the end-to-end metric beside its component costs. For a measurement question, show individual paired differences, run order, or independent fixtures so readers can judge the evidence.

### 086. Local LLM: CPU threads for decoding

> How many CPU threads should a local LLM use for decoding? Hold model, prompt, runtime, and output length fixed. Sweep threads and plot generated tokens per second. Does using every core help this specific model?

### 087. Local LLM: time to first token

> Two inference settings give the same decode rate. Which one answers first? Sweep prompt length and separately measure time to first token. Would you choose the same configuration for chat and document summarization?

### 088. Local LLM: 4-bit speed and quality

> A 4-bit model is smaller. Is it faster at an acceptable quality level? Compare quantizations of one model on fixed prompts and a declared quality check. Show memory, decode rate, and quality together.

### 089. Inference batching window vs p99

> When does batching inference help users as well as the server? Replay a fixed arrival trace and vary the batching window. Plot total tokens per second against p99 response time. Which window fits the latency budget?

### 090. Long context vs next-token time

> How much does a long context slow down the next generated token? Fix output length, vary occupied context, and measure memory and decode time separately from prefill. What context limit would you offer on this hardware?

### 091. Keeping tensors resident on the GPU

> Does keeping tensors on the GPU change the offload decision? Compare a chain with intermediate transfers against one that keeps buffers resident. At which chain length does the preferred implementation switch?

### 092. Renumbering graph vertices

> Can renumbering graph vertices pay for itself across repeated traversals? Hold sources fixed, check distances after relabeling, and include the preprocessing time. How many traversals justify the new order?

### 093. Bloom filter in front of storage

> Would a Bloom filter in front of storage save an actual request? Sweep miss rate and count false positives, backend reads, and total latency. Under which traffic mix is maintaining the filter worthwhile?

### 094. Faster index vs API latency

> A fast index reduces lookup time. Does anyone notice at the API boundary? Replay the same requests before and after the change. Show lookup latency, full response latency, and offered load. What share of the request did you optimize?

### 095. Bounded vs unbounded queue under overload

> What happens when producers keep sending after consumers fall behind? Compare bounded and unbounded queues under the same overload trace. Plot memory, rejected work, and time to recover after the burst.

### 096. Can run order pick the winner?

> Can a benchmark’s run order choose the winner for you? Test two unchanged binaries in fixed order, then interleave them randomly. Plot timings in chronological order. Does the recommendation survive the change?

### 097. Samples needed to see a 5% gain

> How many timing samples do you need to distinguish a 5% improvement? Collect paired runs, choose a precision target, and examine how interval width changes with sample count. Would you ship based on the first five pairs?

### 098. Timer bracket vs the operation

> Does your timing bracket cost more than the operation? Time an empty bracket, then increase operations per batch and consume the results. At what batch size does the per-operation estimate stabilize?

### 099. Does the winner survive a new seed?

> Does the winner survive a different input seed? Pair implementations on each fixture and repeat across independent seeds. Plot within-seed differences. How often would a single lucky fixture have sent you to the wrong implementation?

### 100. Same ranking on a second CPU?

> Would you recommend the same implementation on a second CPU? Use the same source revision, input bytes, and compiler settings. Compare rankings within each machine. Which engineering decision survives the move?
