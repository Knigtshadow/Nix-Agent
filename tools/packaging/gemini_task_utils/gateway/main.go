// High-performance Go Gateway & Python Core Supervisor for Gemini Tasker v3.
// Serves static TypeScript/Three.js UI natively and reverse-proxies /api/* (including
// zero-buffering SSE streams) to the Python Agentic Core on 127.0.0.1:8091.
//
// Build on Windows (0 KB external deps — Go stdlib only):
//   cd gateway && go build -ldflags="-s -w" -o ..\GeminiTaskerGateway.exe .
package main

import (
	"context"
	"encoding/json"
	"flag"
	"fmt"
	"log"
	"net/http"
	"net/http/httputil"
	"net/url"
	"os"
	"os/exec"
	"os/signal"
	"path/filepath"
	"strings"
	"sync"
	"syscall"
	"time"
)

type Supervisor struct {
	rootDir  string
	corePort int
	mu       sync.Mutex
	cmd      *exec.Cmd
	stopping bool
}

func (s *Supervisor) Start(ctx context.Context) {
	go func() {
		for {
			select {
			case <-ctx.Done():
				return
			default:
			}
			if s.isHealthy() {
				time.Sleep(2 * time.Second)
				continue
			}
			s.spawnCore()
			time.Sleep(3 * time.Second)
		}
	}()
}

func (s *Supervisor) isHealthy() bool {
	client := &http.Client{Timeout: 1200 * time.Millisecond}
	resp, err := client.Get(fmt.Sprintf("http://127.0.0.1:%d/api/health", s.corePort))
	if err != nil {
		return false
	}
	_ = resp.Body.Close()
	return resp.StatusCode == http.StatusOK
}

func (s *Supervisor) spawnCore() {
	s.mu.Lock()
	defer s.mu.Unlock()
	if s.stopping {
		return
	}
	serverPy := filepath.Join(s.rootDir, "server.py")
	if _, err := os.Stat(serverPy); err != nil {
		log.Printf("[gateway] server.py not found at %s", serverPy)
		return
	}
	cmd := exec.Command("python", "-u", serverPy, fmt.Sprintf("%d", s.corePort))
	cmd.Dir = s.rootDir
	cmd.Stdout = nil
	cmd.Stderr = nil
	if err := cmd.Start(); err != nil {
		log.Printf("[gateway] failed to spawn Python core: %v", err)
		return
	}
	s.cmd = cmd
	log.Printf("[gateway] spawned Python core PID=%d on :%d", cmd.Process.Pid, s.corePort)
	go func(c *exec.Cmd) { _ = c.Wait() }(cmd)
}

func (s *Supervisor) Stop() {
	s.mu.Lock()
	defer s.mu.Unlock()
	s.stopping = true
	if s.cmd != nil && s.cmd.Process != nil {
		_ = s.cmd.Process.Kill()
	}
}

func main() {
	listenAddr := flag.String("addr", "127.0.0.1:8090", "Gateway listen address")
	corePort := flag.Int("core-port", 8091, "Internal Python agentic core port")
	flag.Parse()

	exePath, _ := os.Executable()
	rootDir := filepath.Dir(exePath)
	if _, err := os.Stat(filepath.Join(rootDir, "ui", "index.html")); err != nil {
		cwd, _ := os.Getwd()
		if _, err2 := os.Stat(filepath.Join(cwd, "ui", "index.html")); err2 == nil {
			rootDir = cwd
		} else {
			rootDir = filepath.Dir(cwd)
		}
	}

	ctx, cancel := context.WithCancel(context.Background())
	defer cancel()

	sup := &Supervisor{rootDir: rootDir, corePort: *corePort}
	sup.Start(ctx)

	targetURL, _ := url.Parse(fmt.Sprintf("http://127.0.0.1:%d", *corePort))
	proxy := httputil.NewSingleHostReverseProxy(targetURL)
	proxy.FlushInterval = 50 * time.Millisecond // real-time SSE flushing

	uiDir := filepath.Join(rootDir, "ui")
	fileServer := http.FileServer(http.Dir(uiDir))

	mux := http.NewServeMux()
	mux.HandleFunc("/api/gateway/status", func(w http.ResponseWriter, r *http.Request) {
		w.Header().Set("Content-Type", "application/json")
		_ = json.NewEncoder(w).Encode(map[string]any{
			"ok":           true,
			"gateway":      "go-stdlib-v3",
			"listen":       *listenAddr,
			"core_port":    *corePort,
			"core_healthy": sup.isHealthy(),
			"root_dir":     rootDir,
		})
	})

	mux.HandleFunc("/api/", func(w http.ResponseWriter, r *http.Request) {
		proxy.ServeHTTP(w, r)
	})

	mux.HandleFunc("/", func(w http.ResponseWriter, r *http.Request) {
		if strings.HasSuffix(r.URL.Path, ".js") {
			w.Header().Set("Content-Type", "application/javascript; charset=utf-8")
		}
		w.Header().Set("Cache-Control", "no-store")
		fileServer.ServeHTTP(w, r)
	})

	srv := &http.Server{
		Addr:              *listenAddr,
		Handler:           mux,
		ReadHeaderTimeout: 10 * time.Second,
	}

	go func() {
		sigCh := make(chan os.Signal, 1)
		signal.Notify(sigCh, os.Interrupt, syscall.SIGTERM)
		<-sigCh
		cancel()
		sup.Stop()
		_ = srv.Shutdown(context.Background())
	}()

	log.Printf("[Gemini Tasker v3 Go Gateway] Listening on http://%s (Python core :%d)", *listenAddr, *corePort)
	if err := srv.ListenAndServe(); err != nil && err != http.ErrServerClosed {
		log.Fatalf("gateway error: %v", err)
	}
}
