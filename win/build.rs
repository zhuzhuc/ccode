use std::env;
use std::path::PathBuf;
use std::process::Command;

fn main() {
    println!("cargo:rerun-if-changed=Resources/ccode.rc");
    println!("cargo:rerun-if-changed=Resources/AppIcon.ico");
    println!("cargo:rerun-if-changed=Resources/app.manifest");
    println!("cargo:rerun-if-changed=Resources/WebView2Loader.x64.dll");

    if env::var("CARGO_CFG_TARGET_OS").as_deref() != Ok("windows") {
        return;
    }

    let manifest_dir = PathBuf::from(env::var("CARGO_MANIFEST_DIR").unwrap());
    let out_dir = PathBuf::from(env::var("OUT_DIR").unwrap());
    let rc_path = manifest_dir.join("Resources").join("ccode.rc");
    let ico_path = manifest_dir.join("Resources").join("AppIcon.ico");

    assert!(ico_path.is_file(), "Missing Resources/AppIcon.ico");
    let resources = manifest_dir.join("Resources");
    let gnu = env::var("CARGO_CFG_TARGET_ENV").as_deref() == Ok("gnu");
    // Recent MinGW GCC drivers automatically append default-manifest.o. Supply
    // our resource object in that slot instead of linking two RT_MANIFEST IDs.
    let auto_manifest = gnu && Command::new(
        env::var_os("RUSTC_LINKER").unwrap_or_else(|| "gcc".into())
    ).arg("-dumpspecs").output().is_ok_and(|output| {
        String::from_utf8_lossy(&output.stdout).contains("if-exists(default-manifest.o%s)")
    });
    let output = out_dir.join(if auto_manifest {
        "default-manifest.o"
    } else if gnu {
        "ccode_res.o"
    } else {
        "ccode.res"
    });
    let mut compiler = if gnu {
        let mut cmd = Command::new("windres");
        cmd.arg(&rc_path).args(["-O", "coff", "-o"]).arg(&output);
        cmd
    } else {
        let target = env::var("TARGET").unwrap();
        let mut cmd = cc::windows_registry::find(&target, "rc.exe")
            .unwrap_or_else(|| Command::new("rc.exe"));
        cmd.arg("/fo").arg(&output).arg(&rc_path);
        cmd
    };
    let status = compiler.current_dir(resources).status()
        .expect("Install the Windows SDK resource compiler or MinGW windres");
    assert!(status.success(), "ccode.rc compilation failed: {status}");
    if auto_manifest {
        println!("cargo:rustc-link-arg-bin=ccode=-B{}/", out_dir.display());
    } else {
        println!("cargo:rustc-link-arg-bin=ccode={}", output.display());
    }
    if gnu {
        copy_webview2_loader_next_to_exe(&out_dir);
    }
}

/// On the MinGW/GNU toolchain, `webview2-com-sys` dynamically links `WebView2Loader.dll`.
/// Copy the matching architecture DLL into the Cargo profile directory (`target/<profile>/`)
/// so launching `target/<profile>/ccode.exe` directly works without a missing-DLL dialog.
fn copy_webview2_loader_next_to_exe(out_dir: &std::path::Path) {
    let arch_dir = match env::var("CARGO_CFG_TARGET_ARCH").as_deref() {
        Ok("x86_64") => "x64",
        Ok("aarch64") => "arm64",
        Ok("x86") => "x86",
        _ => "x64",
    };
    let Some(profile_dir) = out_dir
        .ancestors()
        .find(|p| p.file_name().is_some_and(|n| n == "build"))
        .and_then(|p| p.parent())
    else {
        return;
    };
    let dest = profile_dir.join("WebView2Loader.dll");
    if dest.is_file() {
        return;
    }
    let build_root = profile_dir.join("build");
    if let Some(src) = find_webview2_dll(&build_root, arch_dir, 4) {
        let _ = std::fs::copy(src, dest);
    }
}

fn find_webview2_dll(dir: &std::path::Path, arch_dir: &str, depth: usize) -> Option<PathBuf> {
    if depth == 0 {
        return None;
    }
    let entries = std::fs::read_dir(dir).ok()?;
    for entry in entries.flatten() {
        let path = entry.path();
        if path.is_dir() {
            let candidate = path.join("out").join(arch_dir).join("WebView2Loader.dll");
            if candidate.is_file() {
                return Some(candidate);
            }
            let direct = path.join(arch_dir).join("WebView2Loader.dll");
            if direct.is_file() {
                return Some(direct);
            }
            if let Some(found) = find_webview2_dll(&path, arch_dir, depth - 1) {
                return Some(found);
            }
        }
    }
    None
}
