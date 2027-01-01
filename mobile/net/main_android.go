package main

/*
#include <jni.h>
#include <stdlib.h>
#include <string.h>
static char* tostr(JNIEnv* e,jstring s){const char* p=(*e)->GetStringUTFChars(e,s,0);char* v=strdup(p);(*e)->ReleaseStringUTFChars(e,s,p);return v;}
static jstring js(JNIEnv* e,const char* s){return (*e)->NewStringUTF(e,s);}
*/
import "C"
import (
	"bufio"
	"bytes"
	"compress/zlib"
	"context"
	"encoding/base64"
	"encoding/json"
	"fmt"
	"io"
	"net"
	"os"
	"path/filepath"
	"sort"
	"strings"
	"sync"
	"sync/atomic"
	_ "tailscale.com/feature/androidbin"
	"tailscale.com/tsnet"
	"time"
	"unsafe"
)

var once sync.Once

var mu sync.Mutex
var current net.Conn
var stopNet context.CancelFunc
var queue [][]byte
var queuedBytes int
var lastData atomic.Int64
var wakeDial = make(chan struct{}, 1)
var checking atomic.Bool

// A route callback is a hint, not a transport error. Let the overlay roam first.
// Only discard the same stale socket after another heartbeat interval without data.
//
//export Java_dev_codex_linkprobe_Probe_checkLink
func Java_dev_codex_linkprobe_Probe_checkLink(e *C.JNIEnv, o C.jobject) {
	mu.Lock()
	c := current
	mu.Unlock()
	if c == nil {
		select {
		case wakeDial <- struct{}{}:
		default:
		}
		return
	}
	stamp := lastData.Load()
	if time.Now().UnixMilli()-stamp < 6500 || !checking.CompareAndSwap(false, true) {
		return
	}
	go func() {
		defer checking.Store(false)
		time.Sleep(7 * time.Second)
		mu.Lock()
		stale := current == c && lastData.Load() == stamp
		mu.Unlock()
		if stale {
			c.Close()
		}
	}()
}

// WebView activities may be recreated long after the process has joined.
var nodeEvent, networkEvent, sessionEvent []byte

//export Java_dev_codex_linkprobe_Probe_attach
func Java_dev_codex_linkprobe_Probe_attach(e *C.JNIEnv, o C.jobject) {
	mu.Lock()
	defer mu.Unlock()
	// A fresh UI requests its own list. Never replay old text or operations.
	queue = nil
	queuedBytes = 0
	for _, event := range [][]byte{nodeEvent, networkEvent, sessionEvent} {
		if len(event) > 0 {
			queue = append(queue, event)
			queuedBytes += len(event)
		}
	}
}

func push(b []byte) {
	mu.Lock()
	defer mu.Unlock()
	var msg struct{ Op, S string }
	if json.Unmarshal(b, &msg) != nil {
		return
	}
	switch msg.Op {
	case "network":
		if strings.HasPrefix(msg.S, "node ") {
			nodeEvent = b
		} else {
			networkEvent = b
			sessionEvent = nil
		}
	case "status":
		sessionEvent = b
	}
	if len(queue) > 8 && (msg.Op == "speed" || msg.Op == "progress" || msg.Op == "route") {
		return
	}
	if len(queue) >= 1400 || queuedBytes+len(b) > 12<<20 {
		// A suspended renderer must not tear down an otherwise healthy connection.
		queue = nil
		queuedBytes = 0
		for _, v := range [][]byte{nodeEvent, networkEvent, sessionEvent} {
			if len(v) > 0 {
				queue = append(queue, v)
				queuedBytes += len(v)
			}
		}
		return
	}
	queue = append(queue, b)
	queuedBytes += len(b)
}
func note(s string) { b, _ := json.Marshal(map[string]string{"op": "network", "s": s}); push(b) }

// Reset the idle timer on every read, even while a large JSON line is in flight.
type progressReader struct {
	received bool
	total    atomic.Uint64
	net.Conn
	n    int
	last time.Time
}

func (r *progressReader) Read(p []byte) (int, error) {
	deadline := 55 * time.Second
	if !r.received {
		deadline = 48 * time.Second
	}
	r.SetReadDeadline(time.Now().Add(deadline))
	n, err := r.Conn.Read(p)
	if n > 0 {
		r.received = true
		lastData.Store(time.Now().UnixMilli())
		r.total.Add(uint64(n))
	}
	if n > 0 {
		cut := bytes.LastIndexByte(p[:n], '\n')
		if cut >= 0 {
			r.n = n - cut - 1
		} else {
			r.n += n
		}
		if r.n > 0 && time.Since(r.last) > time.Second {
			r.last = time.Now()
			push([]byte(fmt.Sprintf(`{"op":"progress","bytes":%d}`, r.n)))
		}
	}
	return n, err
}
func (r *progressReader) sample(done <-chan struct{}) {
	tick := time.NewTicker(time.Second)
	defer tick.Stop()
	last := time.Now()
	for {
		select {
		case <-done:
			return
		case now := <-tick.C:
			n := r.total.Swap(0)
			elapsed := now.Sub(last).Seconds()
			last = now
			if elapsed > 0 {
				push([]byte(fmt.Sprintf(`{"op":"speed","bps":%d}`, int64(float64(n)/elapsed))))
			}
		}
	}
}
func keepalive(c net.Conn, done <-chan struct{}) {
	tick := time.NewTicker(5 * time.Second)
	defer tick.Stop()
	for {
		select {
		case <-done:
			return
		case <-tick.C:
			c.SetWriteDeadline(time.Now().Add(4 * time.Second))
			if _, err := c.Write([]byte("{\"op\":\"pong\"}\n")); err != nil {
				c.Close()
				return
			}
		}
	}
}

//export Java_dev_codex_linkprobe_Probe_reconnect
func Java_dev_codex_linkprobe_Probe_reconnect(e *C.JNIEnv, o C.jobject) {
	mu.Lock()
	c := current
	if stopNet != nil {
		stopNet()
	}
	mu.Unlock()
	if c != nil {
		c.Close()
	}
}

// Drop a stalled read without tearing down the authenticated network node.
//
//export Java_dev_codex_linkprobe_Probe_redial
func Java_dev_codex_linkprobe_Probe_redial(e *C.JNIEnv, o C.jobject) {
	mu.Lock()
	c := current
	mu.Unlock()
	if c != nil {
		c.Close()
	}
}

func run(ctx context.Context, srv *tsnet.Server, user string) {
	dir := srv.Dir
	raw, _ := os.ReadFile(filepath.Join(dir, "target"))
	target := strings.TrimSpace(string(raw))
	var lastList string
	refresh := func() {
		client, e := srv.LocalClient()
		if e != nil {
			return
		}
		info, e := client.Status(ctx)
		if e != nil {
			return
		}
		peers := []string{}
		for _, p := range info.Peer {
			if strings.HasPrefix(p.HostName, "cxl-pc-") && fmt.Sprint(p.UserID) == user && p.Online && len(p.TailscaleIPs) > 0 {
				peers = append(peers, p.HostName+"|"+string(p.ID))
			}
		}
		sort.Strings(peers)
		list, _ := json.Marshal(peers)
		if string(list) != lastList {
			tmp := filepath.Join(dir, "peers.tmp")
			if os.WriteFile(tmp, list, 0600) == nil && os.Rename(tmp, filepath.Join(dir, "peers.json")) == nil {
				lastList = string(list)
			}
		}
	}
	refresh()
	watch, stopWatch := context.WithCancel(ctx)
	defer stopWatch()
	go func() {
		ticker := time.NewTicker(12 * time.Second)
		defer ticker.Stop()
		for {
			select {
			case <-watch.Done():
				return
			case <-ticker.C:
				refresh()
			}
		}
	}()

	failures := 0
	lastOK := time.Now()
	lastDial := time.Now()
	lc, e := srv.LocalClient()
	if e != nil {
		return
	}
	for ctx.Err() == nil {
		if failures > 0 && time.Since(lastOK) > 100*time.Second {
			return
		}
		st, e := lc.Status(ctx)
		if e == nil {
			count := 0
			for _, p := range st.Peer {
				if strings.HasPrefix(p.HostName, "cxl-pc-") && fmt.Sprint(p.UserID) == user && p.Online && len(p.TailscaleIPs) > 0 {
					count++
				}
			}
			if target == "" && count > 1 {
				note("choose")
			}
			for _, p := range st.Peer {
				if target == "pause" || (target == "" && count > 1) || (target != "" && string(p.ID) != target) {
					continue
				}
				if !strings.HasPrefix(p.HostName, "cxl-pc-") || fmt.Sprint(p.UserID) != user || len(p.TailscaleIPs) == 0 || !p.Online {
					continue
				}
				lastDial = time.Now()
				cx, cancel := context.WithTimeout(ctx, 5*time.Second)
				c, e := srv.Dial(cx, "tcp", net.JoinHostPort(p.TailscaleIPs[0].String(), "37820"))
				cancel()
				if e != nil {
					failures++
					continue
				}
				mu.Lock()
				if ctx.Err() != nil {
					mu.Unlock()
					c.Close()
					return
				}
				current = c
				lastData.Store(time.Now().UnixMilli())
				mu.Unlock()
				os.WriteFile(filepath.Join(dir, "candidate"), []byte(p.ID), 0600)
				note("waiting " + p.HostName)
				go func() {
					for delay := 1; ; delay = 5 {
						select {
						case <-ctx.Done():
							return
						case <-time.After(time.Duration(delay) * time.Second):
						}
						mu.Lock()
						active := current == c
						mu.Unlock()
						if !active {
							return
						}
						if state, err := lc.Status(ctx); err == nil {
							for _, peer := range state.Peer {
								if peer.HostName == p.HostName {
									push([]byte(fmt.Sprintf(`{"op":"route","direct":%t,"rx":%d}`, peer.CurAddr != "", peer.RxBytes)))
								}
							}
						}
					}
				}()
				done := make(chan struct{})
				go keepalive(c, done)
				reader := &progressReader{Conn: c}
				go reader.sample(done)
				s := bufio.NewScanner(reader)
				s.Buffer(make([]byte, 4096), 8<<20)
				for {

					if !s.Scan() {
						break
					}
					lastOK = time.Now()
					if time.Since(lastDial) > 25*time.Second {
						failures = 0
					}
					if bytes.Equal(s.Bytes(), []byte(`{"op": "ping"}`)) || bytes.Equal(s.Bytes(), []byte(`{"op":"ping"}`)) {
						c.SetWriteDeadline(time.Now().Add(5 * time.Second))
						if _, err := c.Write([]byte("{\"op\":\"pong\"}\n")); err != nil {
							break
						}
						continue
					}

					frame, err := decodeFrame(s.Bytes())
					if err != nil {
						break
					}
					if bytes.Contains(frame, []byte(`"status"`)) && target == "" {
						var evt struct{ Op string }
						if json.Unmarshal(frame, &evt) == nil && evt.Op == "status" {
							target = string(p.ID)
							os.WriteFile(filepath.Join(dir, "target"), []byte(target), 0600)
						}
					}
					push(frame)
				}
				close(done)
				mu.Lock()
				current = nil
				sessionEvent = nil
				mu.Unlock()
				c.Close()
				note("lost")
				if ctx.Err() != nil {
					return
				}
				failures++
				if failures >= 6 {
					return
				}
				break
			}
		}
		wait := 4 * time.Second
		if failures > 0 {
			wait = 300 * time.Millisecond << min(failures-1, 4)
		}
		select {
		case <-ctx.Done():
			return
		case <-wakeDial:
		case <-time.After(wait):
		}
	}
}

//export Java_dev_codex_linkprobe_Probe_boot
func Java_dev_codex_linkprobe_Probe_boot(e *C.JNIEnv, o C.jobject, dir C.jstring) {
	p := C.tostr(e, dir)
	defer C.free(unsafe.Pointer(p))
	once.Do(func() {
		d := C.GoString(p)
		// Limit the embedded TCP MSS on cellular paths. No system VPN settings change.
		os.Setenv("TS_DEBUG_MTU", "960")
		os.Setenv("HOME", d)
		os.Setenv("TMPDIR", d)
		go func() {
			for {
				ctx, cancel := context.WithCancel(context.Background())
				mu.Lock()
				stopNet = cancel
				mu.Unlock()
				boot(ctx, d, "cxl-phone-")
				select {
				case <-ctx.Done():
				case <-time.After(3 * time.Second):
				}
				cancel()
			}
		}()
	})
}

//export Java_dev_codex_linkprobe_Probe_poll
func Java_dev_codex_linkprobe_Probe_poll(e *C.JNIEnv, o C.jobject) C.jstring {
	mu.Lock()
	defer mu.Unlock()
	if len(queue) == 0 {
		return C.jstring(0)
	}
	n := len(queue)
	if n > 80 {
		n = 80
	}
	val := base64.StdEncoding.EncodeToString(append(append([]byte("["), bytes.Join(queue[:n], []byte(","))...), ']'))
	for i, v := range queue[:n] {
		queuedBytes -= len(v)
		queue[i] = nil
	}
	queue = queue[n:]
	p := C.CString(val)
	defer C.free(unsafe.Pointer(p))
	return C.js(e, p)
}

//export Java_dev_codex_linkprobe_Probe_send
func Java_dev_codex_linkprobe_Probe_send(e *C.JNIEnv, o C.jobject, b C.jstring) {
	ptr := C.tostr(e, b)
	defer C.free(unsafe.Pointer(ptr))
	val, err := base64.StdEncoding.DecodeString(C.GoString(ptr))
	if err != nil || !json.Valid(val) {
		return
	}
	mu.Lock()
	c := current
	mu.Unlock()
	if c != nil {
		c.SetWriteDeadline(time.Now().Add(5 * time.Second))
		if _, e := c.Write(append(val, '\n')); e != nil {
			c.Close()
		}
	}
}

// Compression is enabled only after this client advertises z1 on catalog.
func decodeFrame(b []byte) ([]byte, error) {
	if len(b) == 0 || b[0] != '~' {
		return append([]byte(nil), b...), nil
	}
	z, err := zlib.NewReader(base64.NewDecoder(base64.StdEncoding, bytes.NewReader(b[1:])))
	if err != nil {
		return nil, err
	}
	defer z.Close()
	data, err := io.ReadAll(io.LimitReader(z, (8<<20)+1))
	if err != nil || len(data) > 8<<20 || !json.Valid(data) {
		return nil, fmt.Errorf("bad frame")
	}
	return data, nil
}
func main() {}
