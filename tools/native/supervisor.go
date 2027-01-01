// Orion — desktop supervisor (Go).
//
// Launched by the C++ shell (OrionAgent.exe) inside a Windows Job Object.
// Responsibilities:
//   - allocate a free loopback port and start the Python agent backend hidden
//   - gate readiness on /api/health, then report "READY <port>" on stdout
//   - forward backend logs as "LOG <line>" / "ERROR <line>"
//   - watchdog: restart the backend with backoff if it crashes
//   - graceful shutdown on "QUIT" from stdin (POST /api/shutdown, then kill)
//
// Build: go build -trimpath -ldflags "-s -w -H windowsgui" -o orion-supervisor.exe
package main

import (
	"bufio"
	"flag"
	"fmt"
	"net"
	"net/http"
	"os"
	"os/exec"
	"path/filepath"
	"strings"
	"sync"
	"syscall"
	"time"
)

const createNoWindow = 0x08000000

var (
	mu       sync.Mutex
	current  *exec.Cmd
	quitting bool
)

func emit(line string) {
	fmt.Println(line)
}

func findPython(explicit string) (string, error) {
	candidates := []string{}
	if explicit != "" {
		candidates = append(candidates, explicit)
	}
	if env := os.Getenv("ORION_PYTHON"); env != "" {
		candidates = append(candidates, env)
	}
	candidates = append(candidates, "python", "python3")
	for _, c := range candidates {
		if p, err := exec.LookPath(c); err == nil {
			return p, nil
		}
	}
	// Common per-user install locations (Windows).
	if local := os.Getenv("LOCALAPPDATA"); local != "" {
		matches, _ := filepath.Glob(filepath.Join(local, "Programs", "Python", "Python*", "python.exe"))
		if len(matches) > 0 {
			return matches[len(matches)-1], nil
		}
	}
	return "", fmt.Errorf("python not found on PATH (set ORION_PYTHON)")
}

func freePort() (int, error) {
	l, err := net.Listen("tcp", "127.0.0.1:0")
	if err != nil {
		return 0, err
	}
	p := l.Addr().(*net.TCPAddr).Port
	l.Close()
	return p, nil
}

func startBackend(py, appDir string, port int, workspace string) (*exec.Cmd, error) {
	cmd := exec.Command(py, filepath.Join("tools", "server.py"))
	cmd.Dir = appDir
	env := append(os.Environ(),
		fmt.Sprintf("ORION_PORT=%d", port),
		"ORION_DESKTOP=1",
		"PYTHONUNBUFFERED=1",
		"PYTHONDONTWRITEBYTECODE=1",
	)
	if workspace != "" {
		env = append(env, "ORION_WORKSPACE="+workspace)
	}
	cmd.Env = env
	cmd.SysProcAttr = &syscall.SysProcAttr{
		HideWindow:    true,
		CreationFlags: createNoWindow,
	}
	stdout, err := cmd.StdoutPipe()
	if err != nil {
		return nil, err
	}
	stderr, err := cmd.StderrPipe()
	if err != nil {
		return nil, err
	}
	if err := cmd.Start(); err != nil {
		return nil, err
	}
	for _, r := range []struct {
		s   *bufio.Scanner
		tag string
	}{{bufio.NewScanner(stdout), "LOG"}, {bufio.NewScanner(stderr), "LOG"}} {
		r.s.Buffer(make([]byte, 64*1024), 1024*1024)
		go func(sc *bufio.Scanner, tag string) {
			for sc.Scan() {
				emit(tag + " " + sc.Text())
			}
		}(r.s, r.tag)
	}
	return cmd, nil
}

func waitHealthy(port int, timeout time.Duration) bool {
	deadline := time.Now().Add(timeout)
	url := fmt.Sprintf("http://127.0.0.1:%d/api/health", port)
	client := &http.Client{Timeout: 5 * time.Second}
	for time.Now().Before(deadline) {
		mu.Lock()
		q := quitting
		mu.Unlock()
		if q {
			return false
		}
		resp, err := client.Get(url)
		if err == nil {
			resp.Body.Close()
			if resp.StatusCode == 200 {
				return true
			}
		}
		time.Sleep(150 * time.Millisecond)
	}
	return false
}

func shutdownBackend(port int) {
	client := &http.Client{Timeout: 2 * time.Second}
	resp, err := client.Post(fmt.Sprintf("http://127.0.0.1:%d/api/shutdown", port), "application/json", strings.NewReader("{}"))
	if err == nil {
		resp.Body.Close()
	}
}

func main() {
	appDir := flag.String("app", "", "runtime app directory (contains tools/server.py)")
	pyFlag := flag.String("python", "", "python executable override")
	workspace := flag.String("workspace", "", "agent workspace override")
	flag.Parse()

	exe, err := os.Executable()
	if err != nil {
		emit("ERROR cannot resolve executable path: " + err.Error())
		os.Exit(1)
	}
	base := filepath.Dir(exe)
	if *appDir == "" {
		*appDir = filepath.Join(base, "app")
	}
	if _, err := os.Stat(filepath.Join(*appDir, "tools", "server.py")); err != nil {
		emit("ERROR backend not found at " + *appDir + " (tools/server.py missing)")
		os.Exit(1)
	}
	py, err := findPython(*pyFlag)
	if err != nil {
		emit("ERROR " + err.Error())
		os.Exit(1)
	}
	port, err := freePort()
	if err != nil {
		emit("ERROR no free port: " + err.Error())
		os.Exit(1)
	}
	emit(fmt.Sprintf("LOG supervisor: python=%s app=%s port=%d", py, *appDir, port))

	// QUIT listener (stdin pipe from the C++ shell).
	go func() {
		sc := bufio.NewScanner(os.Stdin)
		for sc.Scan() {
			if strings.TrimSpace(sc.Text()) == "QUIT" {
				mu.Lock()
				quitting = true
				cmd := current
				mu.Unlock()
				shutdownBackend(port)
				if cmd != nil && cmd.Process != nil {
					done := make(chan struct{})
					go func() { cmd.Process.Wait(); close(done) }()
					select {
					case <-done:
					case <-time.After(3 * time.Second):
						cmd.Process.Kill()
					}
				}
				os.Exit(0)
			}
		}
		// stdin closed (shell died) -> exit; the Job Object kills the backend.
		mu.Lock()
		quitting = true
		cmd := current
		mu.Unlock()
		if cmd != nil && cmd.Process != nil {
			cmd.Process.Kill()
		}
		os.Exit(0)
	}()

	backoff := time.Second
	for {
		cmd, err := startBackend(py, *appDir, port, *workspace)
		if err != nil {
			emit("ERROR failed to start backend: " + err.Error())
			time.Sleep(backoff)
			backoff *= 2
			if backoff > 15*time.Second {
				backoff = 15 * time.Second
			}
			continue
		}
		mu.Lock()
		current = cmd
		q := quitting
		mu.Unlock()
		if q {
			cmd.Process.Kill()
			return
		}
		if waitHealthy(port, 45*time.Second) {
			emit(fmt.Sprintf("READY %d", port))
			backoff = time.Second
		} else {
			mu.Lock()
			q = quitting
			mu.Unlock()
			if q {
				cmd.Process.Kill()
				return
			}
			emit("ERROR backend did not become healthy in 45s")
		}
		cmd.Wait()
		mu.Lock()
		q = quitting
		mu.Unlock()
		if q {
			return
		}
		emit("LOG backend exited; restarting")
		time.Sleep(backoff)
		backoff *= 2
		if backoff > 15*time.Second {
			backoff = 15 * time.Second
		}
	}
}
