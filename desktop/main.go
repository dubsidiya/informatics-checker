// Проверяльщик — офлайн-окно контрольной для Windows.
// Сборка: sh build.sh
package main

import (
	"archive/zip"
	"bufio"
	"bytes"
	"crypto/sha256"
	_ "embed"
	"encoding/hex"
	"io"
	"os"
	"os/exec"
	"path/filepath"
	"strconv"
	"strings"
	"syscall"
	"time"
	"unsafe"

	"github.com/jchv/go-webview2"
	"golang.org/x/sys/windows"
)

//go:embed app.zip
var appZip []byte

func main() {
	if alreadyRunning() {
		focusExisting()
		return
	}
	dir := runtimeDir()
	if err := os.MkdirAll(dir, 0o755); err != nil {
		showMessage("Не удалось подготовить папку программы.")
		return
	}
	if err := ensureRuntime(dir); err != nil {
		showMessage("Не удалось распаковать программу.")
		return
	}
	cmd, port, errText := startServer(dir)
	if cmd == nil {
		showMessage(errText)
		return
	}
	defer stopServer(cmd)

	view := webview2.NewWithOptions(webview2.WebViewOptions{
		Debug:     true,
		AutoFocus: true,
		DataPath:  filepath.Join(dir, "webview"),
		WindowOptions: webview2.WindowOptions{
			Title:  "Проверяльщик",
			Width:  1280,
			Height: 720,
			IconId: 1,
			Center: true,
		},
	})
	if view == nil {
		showMessage("Не удалось открыть окно. Нужен компонент Microsoft Edge WebView2: он ставится вместе с Edge в Windows 10 и 11.")
		return
	}
	defer view.Destroy()
	view.Navigate("http://127.0.0.1:" + strconv.Itoa(port) + "/control")
	view.Run()
}

func runtimeDir() string {
	base := os.Getenv("LOCALAPPDATA")
	if base == "" {
		base = os.TempDir()
	}
	return filepath.Join(base, "InformaticsChecker")
}

func ensureRuntime(dir string) error {
	sum := sha256.Sum256(appZip)
	want := hex.EncodeToString(sum[:])
	stamp := filepath.Join(dir, "stamp")
	if current, err := os.ReadFile(stamp); err == nil && string(current) == want {
		return nil
	}
	_ = os.RemoveAll(filepath.Join(dir, "python"))
	_ = os.RemoveAll(filepath.Join(dir, "app"))
	reader, err := zip.NewReader(bytes.NewReader(appZip), int64(len(appZip)))
	if err != nil {
		return err
	}
	root := filepath.Clean(dir)
	for _, file := range reader.File {
		rel := filepath.Clean(filepath.FromSlash(file.Name))
		if rel == "." || rel == ".." || strings.HasPrefix(rel, ".."+string(os.PathSeparator)) {
			continue
		}
		target := filepath.Join(root, rel)
		if file.FileInfo().IsDir() {
			if err := os.MkdirAll(target, 0o755); err != nil {
				return err
			}
			continue
		}
		if err := os.MkdirAll(filepath.Dir(target), 0o755); err != nil {
			return err
		}
		in, err := file.Open()
		if err != nil {
			return err
		}
		out, err := os.OpenFile(target, os.O_CREATE|os.O_TRUNC|os.O_WRONLY, 0o755)
		if err != nil {
			in.Close()
			return err
		}
		_, copyErr := io.Copy(out, in)
		in.Close()
		closeErr := out.Close()
		if copyErr != nil {
			return copyErr
		}
		if closeErr != nil {
			return closeErr
		}
	}
	return os.WriteFile(stamp, []byte(want), 0o644)
}

func startServer(dir string) (*exec.Cmd, int, string) {
	python := filepath.Join(dir, "python", "python.exe")
	script := filepath.Join(dir, "app", "offline_server.py")
	cmd := exec.Command(python, script)
	cmd.Dir = filepath.Join(dir, "app")
	cmd.Env = append(os.Environ(), "CHECKER_ENV=dev", "CHECKER_RUNNER=local", "PYTHONUNBUFFERED=1")
	cmd.SysProcAttr = &syscall.SysProcAttr{HideWindow: true, CreationFlags: 0x08000000}
	stdout, err := cmd.StdoutPipe()
	if err != nil {
		return nil, 0, "Не удалось запустить проверку."
	}
	var stderr bytes.Buffer
	cmd.Stderr = &stderr
	if err := cmd.Start(); err != nil {
		return nil, 0, "Не удалось запустить проверку. Файл программы, похоже, повреждён."
	}
	line := make(chan string, 1)
	go func() {
		reader := bufio.NewReader(stdout)
		text, _ := reader.ReadString('\n')
		line <- strings.TrimSpace(text)
	}()
	select {
	case text := <-line:
		if strings.HasPrefix(text, "PORT ") {
			port, err := strconv.Atoi(strings.TrimPrefix(text, "PORT "))
			if err == nil && port > 0 {
				return cmd, port, ""
			}
		}
		stopServer(cmd)
		detail := strings.TrimSpace(stderr.String())
		if detail == "" {
			detail = "Проверка не открылась."
		}
		return nil, 0, detail
	case <-time.After(20 * time.Second):
		stopServer(cmd)
		return nil, 0, "Проверка слишком долго запускается."
	}
}

func stopServer(cmd *exec.Cmd) {
	if cmd == nil || cmd.Process == nil {
		return
	}
	kill := exec.Command("taskkill", "/F", "/T", "/PID", strconv.Itoa(cmd.Process.Pid))
	kill.SysProcAttr = &syscall.SysProcAttr{HideWindow: true, CreationFlags: 0x08000000}
	_ = kill.Run()
	_ = cmd.Wait()
}

var appMutex windows.Handle

func alreadyRunning() bool {
	name, err := windows.UTF16PtrFromString("Local\\InformaticsChecker")
	if err != nil {
		return false
	}
	handle, err := windows.CreateMutex(nil, true, name)
	if err == windows.ERROR_ALREADY_EXISTS {
		if handle != 0 {
			_ = windows.CloseHandle(handle)
		}
		return true
	}
	appMutex = handle
	return false
}

func focusExisting() {
	class, err := windows.UTF16PtrFromString("webview")
	if err != nil {
		showMessage("Проверяльщик уже открыт.")
		return
	}
	hwnd, _, _ := procFindWindowW.Call(uintptr(unsafe.Pointer(class)), 0)
	if hwnd == 0 {
		showMessage("Проверяльщик уже открыт.")
		return
	}
	_, _, _ = procShowWindow.Call(hwnd, 9)
	_, _, _ = procSetForegroundWindow.Call(hwnd)
}

func showMessage(text string) {
	title, _ := windows.UTF16PtrFromString("Проверяльщик")
	body, _ := windows.UTF16PtrFromString(text)
	_, _ = windows.MessageBox(0, body, title, windows.MB_ICONINFORMATION|windows.MB_OK)
}

var (
	modUser32               = windows.NewLazySystemDLL("user32.dll")
	procFindWindowW         = modUser32.NewProc("FindWindowW")
	procShowWindow          = modUser32.NewProc("ShowWindow")
	procSetForegroundWindow = modUser32.NewProc("SetForegroundWindow")
)
