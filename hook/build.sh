#!/bin/bash
# Build our koeicda.dll (text hook + runtime EXE patches) -> ../build/KOEICDA.DLL.
# Generated inputs in ../build: dict.h (mkdict.py), patches.h (tools/patchgen.py; empty if missing), dialogs.h (tools/dlg.py), pinyin.h (tools/pinyin.py).
# Needs clang, lld-link, llvm-dlltool.
set -e
cd "$(dirname "$0")"
B=../build; mkdir -p $B
[ -f $B/dict.h ] || printf 'static const struct ent DICT[1];\n#define NDICT 0\nstatic const u8 LENS[1];\n#define NLENS 0\n' > $B/dict.h
[ -f $B/dialogs.h ] || printf 'static const u8 RLIT[1];\nstatic const struct rstep RSTEPS[1];\n#define NRES 0u\nstatic const struct res RES[1];\n' > $B/dialogs.h
[ -f $B/pinyin.h ] || ../.venv/bin/python ../tools/pinyin.py $B/pinyin.h
[ -f $B/patches.h ] || printf 'static u8 BLOB[1];\n#define NPATCHES 0u\nstatic const struct patch PATCHES[1];\n' > $B/patches.h
printf 'LIBRARY KERNEL32.dll\nEXPORTS\nGetModuleFileNameA@12\nCreateFileA@28\nWriteFile@20\nSetFilePointer@16\nGetFileAttributesA@4\nVirtualProtect@16\nFlushInstructionCache@12\nGetCurrentProcess@0\nReadFile@20\nGetFileSize@8\nCloseHandle@4\nCreateDirectoryA@8\nMoveFileExA@12\nDeleteFileA@4\nVirtualAlloc@16\nVirtualFree@12\nCreateThread@24\nSleep@4\nGetCurrentProcessId@0\nTerminateProcess@8\nAddVectoredExceptionHandler@8\nSetUnhandledExceptionFilter@4\n' > $B/kernel32.def
printf 'LIBRARY GDI32.dll\nEXPORTS\nGetObjectA@12\nGetTextMetricsA@8\nSelectObject@8\nGetCurrentObject@8\nDeleteObject@4\n' > $B/gdi32.def
llvm-dlltool -m i386 -k -d $B/kernel32.def -l $B/kernel32.lib
llvm-dlltool -m i386 -k -d $B/gdi32.def -l $B/gdi32.lib
printf 'LIBRARY USER32.dll\nEXPORTS\nGetAsyncKeyState@4\nGetForegroundWindow@0\nGetWindowThreadProcessId@8\nPostMessageA@16\nGetGuiResources@8\n' > $B/user32.def
llvm-dlltool -m i386 -k -d $B/user32.def -l $B/user32.lib
CC="clang --target=i686-pc-windows-msvc -O2 -ffreestanding -fno-builtin -nostdlib -Wall -I$B"
$CC -c koeicda.c -o $B/koeicda.o
$CC -c hook.c -o $B/hook.o
$CC -c exepatch.c -o $B/exepatch.o
$CC -c datafiles.c -o $B/datafiles.o
$CC -c movie.c -o $B/movie.o
$CC -c msgtext.c -o $B/msgtext.o
$CC -c sprite.c -o $B/sprite.o
$CC -c dialogs.c -o $B/dialogs.o
$CC -c namein.c -o $B/namein.o
$CC -c crash.c -o $B/crash.o
$CC -c battle.c -o $B/battle.o
# the CDAudio* exports forward to Koei's original DLL, renamed koeicda_orig.dll by the installer
EXPORTS=""
for f in Close EjectMedia GetDriveLetter GetNumDrives GetNumTracks GetPlayingPos GetStartPos GetTrackLength \
         Initialize IsInserted IsPlaying NextPlay NextPlayTrack Open Pause Play PlayTrack Resume Stop Terminate; do
    EXPORTS="$EXPORTS /export:CDAudio$f=koeicda_orig.CDAudio$f"
done
lld-link /dll /nodefaultlib /entry:DllMain /machine:x86 /out:$B/KOEICDA.DLL $B/koeicda.o $B/hook.o $B/exepatch.o $B/datafiles.o $B/movie.o $B/msgtext.o $B/sprite.o $B/dialogs.o $B/namein.o $B/crash.o $B/battle.o \
    $B/kernel32.lib $B/gdi32.lib $B/user32.lib $EXPORTS
echo built $B/KOEICDA.DLL
