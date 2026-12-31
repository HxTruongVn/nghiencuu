// Build: GOOS=windows GOARCH=amd64 go build -trimpath -ldflags="-s -w" -o Crop_print.exe bootstrap/main.go bootstrap/lock_windows.go
package main

import (
	"archive/zip"
	"context"
	"crypto/sha256"
	"fmt"
	"io"
	"net/http"
	"os"
	"os/exec"
	"path/filepath"
	"strings"
	"time"
)

const uvURL = "https://files.pythonhosted.org/packages/11/0b/50e13ebc1eedb36d88524b7740f78351be33213073e3faf81ac8925d0c6e/uv-0.9.18-py3-none-win_amd64.whl"
const wheelSHA = "c82b0e2e36b33e2146fba5f0ae6906b9679b3b5fe6a712e5d624e45e441e58e9"
const exeSHA = "c2a8945544a94b91f5e9e2aee1515719db6460197f7a6f02ac3d238464e94159"
const compatible = "import sys,struct,venv,ensurepip; assert sys.version_info[:2] in [(3,10),(3,11),(3,12)] and struct.calcsize('P')==8 and sys.platform=='win32'"
const imports = "import numpy,cv2,PIL.Image,PySide6.QtWidgets,win32print,win32ui"

func run(exe string, args ...string) error {
	cmd := exec.Command(exe, args...)
	cmd.Stdout = os.Stdout
	cmd.Stderr = os.Stderr
	cmd.Stdin = os.Stdin
	return cmd.Run()
}
func probe(exe string, args ...string) string {
	ctx, cancel := context.WithTimeout(context.Background(), 45*time.Second)
	defer cancel()
	b, err := exec.CommandContext(ctx, exe, args...).Output()
	if err != nil {
		return ""
	}
	return strings.TrimSpace(string(b))
}
func findPython() string {
	for _, name := range []string{"py.exe", "python.exe", "python3.exe"} {
		path, err := exec.LookPath(name)
		if err != nil || strings.Contains(strings.ToLower(path), "\\windowsapps\\") {
			continue
		}
		options := []string{""}
		if name == "py.exe" {
			options = []string{"-3.12", "-3.11", "-3.10"}
		}
		for _, version := range options {
			args := []string{"-I", "-X", "utf8", "-c", compatible + ";print(sys.executable)"}
			if version != "" {
				args = append([]string{version}, args...)
			}
			if p := probe(path, args...); filepath.IsAbs(p) {
				return p
			}
		}
	}
	return ""
}
func digest(path string) string {
	f, e := os.Open(path)
	if e != nil {
		return ""
	}
	defer f.Close()
	h := sha256.New()
	if _, e = io.Copy(h, f); e != nil {
		return ""
	}
	return fmt.Sprintf("%x", h.Sum(nil))
}
func getUV(dir string) (string, error) {
	dest := filepath.Join(dir, "uv-0.9.18.exe")
	if digest(dest) == exeSHA {
		return dest, nil
	}
	fmt.Println("Downloading Python installer (uv, 22 MB)...")
	client := http.Client{Timeout: 10 * time.Minute}
	resp, e := client.Get(uvURL)
	if e != nil {
		return "", e
	}
	defer resp.Body.Close()
	if resp.StatusCode != 200 {
		return "", fmt.Errorf("uv: %s", resp.Status)
	}
	file, e := os.CreateTemp(dir, "uv-*.whl")
	if e != nil {
		return "", e
	}
	defer os.Remove(file.Name())
	_, e = io.Copy(file, io.LimitReader(resp.Body, 26000000))
	file.Close()
	if e != nil {
		return "", e
	}
	if digest(file.Name()) != wheelSHA {
		return "", fmt.Errorf("uv download checksum failed")
	}
	z, e := zip.OpenReader(file.Name())
	if e != nil {
		return "", e
	}
	defer z.Close()
	for _, f := range z.File {
		if f.Name != "uv-0.9.18.data/scripts/uv.exe" {
			continue
		}
		r, e := f.Open()
		if e != nil {
			return "", e
		}
		defer r.Close()
		tmp, e := os.CreateTemp(dir, "installer-*")
		if e != nil {
			return "", e
		}
		defer os.Remove(tmp.Name())
		_, e = io.Copy(tmp, r)
		tmp.Close()
		if e != nil {
			return "", e
		}
		if digest(tmp.Name()) != exeSHA {
			return "", fmt.Errorf("uv executable checksum failed")
		}
		return dest, os.Rename(tmp.Name(), dest)
	}
	return "", fmt.Errorf("uv.exe missing")
}
func launch() error {
	path, e := os.Executable()
	if e != nil {
		return e
	}
	app := filepath.Dir(path)
	entry := filepath.Join(app, "HxTruong_Studio.pyw")
	if _, e = os.Stat(entry); e != nil {
		return fmt.Errorf("Extract the complete ZIP first: %w", e)
	}
	base, e := os.UserCacheDir()
	if e != nil {
		return e
	}
	root := filepath.Join(base, "HxTruong", "Crop_print")
	rt := filepath.Join(root, "runtime")
	if e = os.MkdirAll(rt, 0755); e != nil {
		return e
	}
	for _, k := range []string{"PYTHONHOME", "PYTHONPATH", "VIRTUAL_ENV", "PYLAUNCHER_ALLOW_INSTALL", "PYLAUNCHER_ALWAYS_INSTALL", "UV_PYTHON", "QT_PLUGIN_PATH", "QT_QPA_PLATFORM_PLUGIN_PATH"} {
		os.Unsetenv(k)
	}
	os.Setenv("PYTHONNOUSERSITE", "1")
	os.Setenv("PYTHONUTF8", "1")
	os.Setenv("UV_NATIVE_TLS", "true")
	os.Setenv("CROP_PRINT_HOME", root)
	os.Setenv("UV_PYTHON_INSTALL_DIR", filepath.Join(rt, "python"))
	os.Setenv("UV_CACHE_DIR", filepath.Join(rt, "cache"))
	os.Setenv("PIP_DISABLE_PIP_VERSION_CHECK", "1")
	fmt.Println("Crop_print | Checking local environment...")
	req := filepath.Join(app, "requirements-windows.txt")
	hash := digest(req) + digest(filepath.Join(app, "requirements.txt"))
	if len(hash) != 128 {
		return fmt.Errorf("Missing requirements files")
	}
	id := fmt.Sprintf("%x", sha256.Sum256([]byte(hash)))[:12]
	env := filepath.Join(root, ".venv-"+id)
	py := filepath.Join(env, "Scripts", "python.exe")
	valid := func() bool {
		return probe(py, "-I", "-c", compatible+";import pip;assert sys.prefix!=sys.base_prefix;print('ok')") == "ok"
	}
	ready := func() bool { return probe(py, "-I", "-c", imports+";print('ok')") == "ok" }
	if !valid() || !ready() {
		setup := func() error {
			lock := filepath.Join(root, "setup.lock")
			release, err := setupLock(lock)
			if err != nil {
				return fmt.Errorf("Close any other Crop_print installer, then retry: %w", err)
			}
			defer release()
			if valid() && ready() {
				return nil
			}
			if !valid() {
				if _, err := os.Stat(env); err == nil {
					old := env + time.Now().Format(".backup-20060102-150405")
					if err = os.Rename(env, old); err != nil {
						return err
					}
					fmt.Println("Previous environment preserved:", old)
				}
				system := findPython()
				if system != "" {
					fmt.Println("Creating environment using", system)
					if err := run(system, "-I", "-m", "venv", env); err != nil {
						return err
					}
				} else {
					fmt.Println("No compatible system Python. Installing private Python 3.12...")
					uv, err := getUV(rt)
					if err != nil {
						return err
					}
					if err = run(uv, "venv", "--no-config", "--managed-python", "--python", "3.12", "--seed", env); err != nil {
						return err
					}
				}
				if !valid() {
					return fmt.Errorf("Invalid Python environment: %s", env)
				}
			}
			fmt.Println("Installing base libraries. No AI models will be downloaded.")
			if err := run(py, "-I", "-m", "pip", "--isolated", "install", "--only-binary=:all:", "-r", req); err != nil {
				return err
			}
			return run(py, "-I", "-c", imports)
		}
		if e = setup(); e != nil {
			return e
		}
	}
	fmt.Println("Starting Crop_print...")
	return run(py, append([]string{entry}, os.Args[1:]...)...)
}
func main() {
	if e := launch(); e != nil {
		fmt.Println("Crop_print:", e, "\nCheck your connection, disk space and the error above. Press Enter to close.")
		fmt.Scanln()
		os.Exit(1)
	}
}

