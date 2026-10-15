fn main() {
    // web/dist is embedded with include_dir!; rebuild when it changes.
    println!("cargo:rerun-if-changed=../../web/dist");
    tauri_build::build()
}
