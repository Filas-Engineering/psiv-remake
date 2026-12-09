# The engine as a static WebAssembly archive, for a .NET browser-wasm app to link in through NativeFileReference:
#
#   make browser-native         builds build/browser-native/libpsiv_session.a
#   make browser-native-check   checks its exports and that the build is reproducible
#   make browser-native-test    links the C tests against it and runs them under Node
#   make browser-native-dotnet  links it into a .NET browser-wasm app that drives the C# binding under Node
#
# It compiles core, events, game and c/psiv_session.cpp with the emscripten that `dotnet workload install wasm-tools`
# puts under $(DOTNET_PACKS), with the flags the .NET browser runtime links with (-fwasm-exceptions, so the C++ exceptions
# the library catches at its boundary are native WebAssembly ones). Nothing here reads the host's compiler, the time or
# the checkout's path, so the same sources and toolchain give the same bytes.

DOTNET_PACKS ?= $(dir $(DOTNET))packs

BN = $(BUILD)/browser-native
BROWSER_SMOKE = csharp/Psiv.Session.Browser.Smoke/Psiv.Session.Browser.Smoke.csproj
BN_LIB = $(BN)/libpsiv_session.a

# The workload's packs, whichever emscripten version it carries.
BN_SDK = $(firstword $(wildcard $(DOTNET_PACKS)/Microsoft.NET.Runtime.Emscripten.*.Sdk.*/*/tools))
BN_NODE = $(firstword $(wildcard $(DOTNET_PACKS)/Microsoft.NET.Runtime.Emscripten.*.Node.*/*/tools))
BN_PYTHON = $(firstword $(wildcard $(DOTNET_PACKS)/Microsoft.NET.Runtime.Emscripten.*.Python.*/*/tools))
BN_PYTHON_BIN = $(if $(BN_PYTHON),$(BN_PYTHON)/bin/python3,$(shell command -v python3))
BN_CACHE = $(firstword $(wildcard $(DOTNET_PACKS)/Microsoft.NET.Runtime.Emscripten.*.Cache.*/*/tools))

# The packs' own setup (what the SDK's BrowserWasmApp.targets exports before it calls emcc).
BN_ENV = PATH="$(BN_SDK)/emscripten:$(BN_SDK)/bin:$(BN_NODE)/bin:$$PATH" \
	EMSDK_PYTHON="$(BN_PYTHON_BIN)" \
	DOTNET_EMSCRIPTEN_NODE_JS="$(BN_NODE)/bin/node" \
	DOTNET_EMSCRIPTEN_LLVM_ROOT="$(BN_SDK)/bin" \
	DOTNET_EMSCRIPTEN_BINARYEN_ROOT="$(BN_SDK)" \
	EM_CACHE="$(BN_CACHE)/emscripten/cache" EM_FROZEN_CACHE=1 \
	SOURCE_DATE_EPOCH=0
BN_CXX = $(BN_ENV) em++
BN_CC = $(BN_ENV) emcc
BN_AR = $(BN_ENV) emar
BN_NM = $(BN_SDK)/bin/llvm-nm
BN_NODE_BIN = $(BN_NODE)/bin/node

BN_COMMON = -std=c++17 -Wall -Wextra -Werror -O2 -fwasm-exceptions -fvisibility=hidden -fvisibility-inlines-hidden \
	-ffile-prefix-map=$(CURDIR)=. -MMD -MP
BN_CXXFLAGS_core = $(BN_COMMON) -I$(CORE)/include
BN_CXXFLAGS_events = $(BN_COMMON) -I$(EVENTS)/include -I$(EVENTS)/src
BN_CXXFLAGS_game = $(BN_COMMON) -I$(GAME)/include -I$(CORE)/include -I$(EVENTS)/include
BN_CXXFLAGS_c = $(BN_COMMON) -DPSIV_BUILDING -Ic -I$(GAME)/include -I$(CORE)/include -I$(EVENTS)/include

# Sorted, so the archive's member order does not depend on the filesystem.
BN_OBJS = \
	$(sort $(patsubst $(CORE)/src/%.cpp,$(BN)/core/%.o,$(wildcard $(CORE)/src/*.cpp))) \
	$(sort $(patsubst $(EVENTS)/src/%.cpp,$(BN)/events/%.o,$(wildcard $(EVENTS)/src/*.cpp))) \
	$(sort $(patsubst $(GAME)/src/%.cpp,$(BN)/game/%.o,$(wildcard $(GAME)/src/*.cpp))) \
	$(BN)/c/psiv_session.o

.PHONY: browser-native browser-native-check browser-native-dotnet browser-native-test browser-native-toolchain

browser-native-toolchain:
	@test -n "$(BN_SDK)" -a -n "$(BN_NODE)" -a -x "$(BN_PYTHON_BIN)" -a -n "$(BN_CACHE)" || { \
		echo "emscripten packs not found under $(DOTNET_PACKS): run '$(DOTNET) workload install wasm-tools'"; exit 1; }

browser-native: $(BN_LIB)

$(BN_OBJS): | browser-native-toolchain

$(BN_LIB): $(BN_OBJS)
	@rm -f $@
	@$(BN_AR) rcsD $@ $(BN_OBJS)
	@echo "EMAR $@"
	@$(BN_ENV) em++ --version | head -n 1 > $(BN)/toolchain.txt

$(BN)/core/%.o: $(CORE)/src/%.cpp
	@mkdir -p $(dir $@)
	@echo "EM++ $<"
	@$(BN_CXX) $(BN_CXXFLAGS_core) -c $< -o $@

$(BN)/events/%.o: $(EVENTS)/src/%.cpp
	@mkdir -p $(dir $@)
	@echo "EM++ $<"
	@$(BN_CXX) $(BN_CXXFLAGS_events) -c $< -o $@

$(BN)/game/%.o: $(GAME)/src/%.cpp
	@mkdir -p $(dir $@)
	@echo "EM++ $<"
	@$(BN_CXX) $(BN_CXXFLAGS_game) -c $< -o $@

$(BN)/c/psiv_session.o: c/psiv_session.cpp
	@mkdir -p $(dir $@)
	@echo "EM++ $<"
	@$(BN_CXX) $(BN_CXXFLAGS_c) -c $< -o $@

# Every psiv_ function the header declares is defined in the archive, and nothing else of ours leaks out as a symbol.
browser-native-check: $(BN_LIB)
	grep -o -E '\bpsiv_[a-z0-9_]+\(' c/psiv_session.h | tr -d '(' | sort -u > $(BN)/declared.txt
	$(BN_NM) --defined-only --extern-only $(BN_LIB) 2>/dev/null | awk '$$2 == "T" && $$3 ~ /^psiv_/ { print $$3 }' | sort -u > $(BN)/defined.txt
	diff $(BN)/declared.txt $(BN)/defined.txt
	@echo "browser-native: $$(wc -l < $(BN)/defined.txt | tr -d ' ') psiv_ functions defined, as declared"
	rm -rf $(BN)/repro && mkdir -p $(BN)/repro
	$(MAKE) --no-print-directory -B BN=$(BN)/repro browser-native >/dev/null
	cmp $(BN_LIB) $(BN)/repro/libpsiv_session.a
	rm -rf $(BN)/repro
	@echo "browser-native: a clean rebuild is byte-identical ($$(shasum -a 256 $(BN_LIB) | cut -c1-16))"

# The managed binding in a browser-wasm app on Node (csharp/Psiv.Session.Browser.Smoke), linked against the archive.
browser-native-dotnet: $(BN_LIB)
	$(DOTNET) build $(BROWSER_SMOKE) -c Release -nologo -v q -warnaserror
	PATH="$(BN_NODE)/bin:$$PATH" node $(dir $(BROWSER_SMOKE))bin/Release/net10.0/browser-wasm/AppBundle/main.mjs

# The C tests and the playthrough, compiled for WebAssembly and linked against the archive. NODERAWFS lets them read the
# data directories and write saves on the host disk.
BN_TEST_FLAGS = -O1 -fwasm-exceptions -sNODERAWFS=1 -sALLOW_MEMORY_GROWTH=1 -sSTACK_SIZE=1048576 -sEXIT_RUNTIME=1

$(BN)/test_api.js: c/tests/test_api.c $(BN_LIB)
	@echo "EMCC $<"
	@$(BN_CC) -std=c11 -Ic $(BN_TEST_FLAGS) c/tests/test_api.c $(BN_LIB) -lstdc++ -o $@

$(BN)/playthrough.js: c/tests/playthrough.c $(BN_LIB)
	@echo "EMCC $<"
	@$(BN_CC) -std=c11 -Ic $(BN_TEST_FLAGS) c/tests/playthrough.c $(BN_LIB) -lstdc++ -o $@

browser-native-test: $(BN)/test_api.js $(BN)/playthrough.js $(ACTOR_DATA) $(INTERACT_DATA) $(BACKGROUND_DATA) $(SCENE_DATA) $(MOTION_DATA)
	rm -rf $(BN)/scratch $(BN)/saves_wasm
	PATH="$(BN_NODE)/bin:$$PATH" node $(BN)/test_api.js --data $(GAME)/data --actor-data $(ACTOR_DATA) --interact-data $(INTERACT_DATA) --background-data $(BACKGROUND_DATA) --scene-data $(SCENE_DATA) --motion-data $(MOTION_DATA) --scratch $(BN)/scratch
	PATH="$(BN_NODE)/bin:$$PATH" node $(BN)/playthrough.js --data $(GAME)/data --seed 6 --auto-battle --script $(SCRIPT) --saves $(BN)/saves_wasm > $(BN)/playthrough_wasm.txt
	cmp $(BN)/playthrough_wasm.txt $(GAME)/tests/expected/playthrough.txt
	@echo "browser-native: the C tests pass on WebAssembly and the playthrough matches the golden transcript"

-include $(BN_OBJS:.o=.d)
