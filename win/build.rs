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

    if !ico_path.is_file() {
        println!(
            "cargo:warning=Missing Resources/AppIcon.ico; run `python win/scripts/make_ico.py mac/Resources/AppIcon-1024.png win/Resources/AppIcon.ico` first."
        );
        return;
    }

    let target_env = env::var("CARGO_CFG_TARGET_ENV").unwrap_or_default();
    if target_env == "gnu" {
        let obj_path = out_dir.join("ccode_res.o");
        let status = Command::new("windres")
            .arg("-I")
            .arg(manifest_dir.join("Resources"))
            .arg(&rc_path)
            .arg("-O")
            .arg("coff")
            .arg("-o")
            .arg(&obj_path)
            .status();
        match status {
            Ok(s) if s.success() => {
                println!("cargo:rustc-link-arg={}", obj_path.display());
            }
            Ok(s) => {
                println!("cargo:warning=windres exited with status {s}; icon/manifest not embedded.");
            }
            Err(err) => {
                println!("cargo:warning=windres not found ({err}); icon/manifest not embedded.");
            }
        }
        copy_webview2_loader_next_to_exe(&out_dir);
    } else if target_env == "msvc" {
        let res_path = out_dir.join("ccode.res");
        let status = Command::new("rc.exe")
            .arg("/fo")
            .arg(&res_path)
            .arg(&rc_path)
            .status();
        if let Ok(s) = status {
            if s.success() {
                println!("cargo:rustc-link-arg={}", res_path.display());
            }
        }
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
