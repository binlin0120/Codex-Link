package main

import (
	"bufio"
	"context"
	"encoding/json"
	"fmt"
	"io"
	"net"
	"os"
	"strings"
	"tailscale.com/tsnet"
	"time"
)

func note(s string) { fmt.Println(s) }

var local, key string

func main() {
	reader := bufio.NewReader(os.Stdin)
	line, e := reader.ReadString('\n')
	if e != nil {
		return
	}
	fields := strings.Fields(line)
	if len(fields) != 2 {
		return
	}
	local = "127.0.0.1:" + fields[0]
	key = fields[1]
	ctx, cancel := context.WithCancel(context.Background())
	defer cancel()
	go func() { io.Copy(io.Discard, reader); cancel() }()
	boot(ctx, os.Args[1], "cxl-pc-")
}
func run(ctx context.Context, srv *tsnet.Server, user string) {
	lc, e := srv.LocalClient()
	if e != nil {
		return
	}
	ln, e := srv.Listen("tcp", ":37820")
	if e != nil {
		return
	}
	defer ln.Close()
	go func() { <-ctx.Done(); ln.Close() }()
	for {
		c, e := ln.Accept()
		if e != nil {
			return
		}
		go func(c net.Conn) {
			defer c.Close()
			cx, cancel := context.WithTimeout(ctx, 7*time.Second)
			defer cancel()
			w, e := lc.WhoIs(cx, c.RemoteAddr().String())
			if e != nil || w.Node == nil || fmt.Sprint(w.Node.User) != user || !strings.HasPrefix(w.Node.Hostinfo.Hostname(), "cxl-phone-") || w.Node.StableID == "" {
				return
			}
			dst, e := net.DialTimeout("tcp", local, 3*time.Second)
			if e != nil {
				return
			}
			defer dst.Close()
			if json.NewEncoder(dst).Encode([]string{key, string(w.Node.StableID), w.Node.Hostinfo.Hostname()}) != nil {
				return
			}
			go func() { io.Copy(c, dst); c.Close() }()
			io.Copy(dst, c)
		}(c)
	}
}
