package main

import (
	"net"
	"sync"
	"time"
)

var pong = []byte("{\"op\":\"pong\"}\n")

// A WebView JavascriptInterface call is synchronous. Queue only for the
// original socket: never retry a command on a replacement connection.
type outbox struct {
	conn   net.Conn
	frames chan []byte
	done   chan struct{}
	once   sync.Once
}

func newOutbox(c net.Conn) *outbox {
	return &outbox{conn: c, frames: make(chan []byte, 64), done: make(chan struct{})}
}

func (w *outbox) stop() {
	w.once.Do(func() { close(w.done); go w.conn.Close() })
}

func (w *outbox) enqueue(frame []byte) {
	select {
	case <-w.done:
	case w.frames <- frame:
	default:
		// Report a disconnect rather than silently dropping a request or blocking the UI.
		w.stop()
	}
}

func (w *outbox) run() {
	tick := time.NewTicker(5 * time.Second)
	defer tick.Stop()
	defer w.stop()
	for {
		var frame []byte
		select {
		case <-w.done:
			return
		case <-tick.C:
			frame = pong
		case frame = <-w.frames:
		}
		select {
		case <-w.done:
			return
		default:
		}
		if w.conn.SetWriteDeadline(time.Now().Add(5*time.Second)) != nil {
			return
		}
		if n, err := w.conn.Write(frame); err != nil || n != len(frame) {
			return
		}
	}
}
