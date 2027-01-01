package main

import (
	"io"
	"net"
	"testing"
	"time"
)

func TestOutboxOrder(t *testing.T) {
	a, b := net.Pipe()
	defer b.Close()
	w := newOutbox(a)
	go w.run()
	defer w.stop()
	b.SetReadDeadline(time.Now().Add(time.Second))
	w.enqueue([]byte("first\n"))
	w.enqueue([]byte("second\n"))
	buf := make([]byte, len("first\nsecond\n"))
	if _, e := io.ReadFull(b, buf); e != nil || string(buf) != "first\nsecond\n" {
		t.Fatal(e, string(buf))
	}
}
func TestOutboxBlocked(t *testing.T) {
	a, b := net.Pipe()
	defer b.Close()
	w := newOutbox(a)
	defer w.stop()
	ended := make(chan struct{})
	go func() { w.run(); close(ended) }()
	t0 := time.Now()
	for i := 0; i < cap(w.frames)+2; i++ {
		w.enqueue([]byte("old\n"))
	}
	if time.Since(t0) > 200*time.Millisecond {
		t.Fatal("blocked the submitter")
	}
	select {
	case <-ended:
	case <-time.After(time.Second):
		t.Fatal("overflow must stop blocked writer")
	}
	c, d := net.Pipe()
	defer d.Close()
	next := newOutbox(c)
	go next.run()
	defer next.stop()
	w.enqueue([]byte("stale\n"))
	next.enqueue([]byte("new\n"))
	d.SetReadDeadline(time.Now().Add(time.Second))
	buf := make([]byte, 4)
	if _, e := io.ReadFull(d, buf); e != nil || string(buf) != "new\n" {
		t.Fatal("stale frame after redial")
	}
}
