package main

import (
	"context"
	"crypto/rand"
	"encoding/hex"
	"fmt"
	"io"
	"log"
	"net/url"
	"os"
	"path/filepath"
	"strings"
	"tailscale.com/tsnet"
	"time"
)

func boot(ctx context.Context, dir, prefix string) {
	log.SetOutput(io.Discard)
	file := filepath.Join(dir, "node-id")
	b, _ := os.ReadFile(file)
	if len(b) != 8 {
		v := make([]byte, 4)
		rand.Read(v)
		b = []byte(hex.EncodeToString(v))
		if os.WriteFile(file, b, 0600) != nil {
			note("error")
			return
		}
	}
	name := prefix + string(b)
	note("node " + name)
	srv := &tsnet.Server{Dir: dir, Hostname: name, Logf: func(string, ...any) {}, UserLogf: func(f string, a ...any) {
		for _, s := range strings.Fields(fmt.Sprintf(f, a...)) {
			u, e := url.Parse(s)
			if e == nil && u.Scheme == "https" && u.Host == "login.tailscale.com" && strings.HasPrefix(u.Path, "/a/") {
				note("auth " + s)
			}
		}
	}}
	defer srv.Close()
	st, e := srv.Up(ctx)
	if e != nil {
		note("offline")
		return
	}
	if _, err := os.Stat(filepath.Join(dir, "signout.request")); err == nil {
		deadline, stop := context.WithTimeout(ctx, 10*time.Second)
		defer stop()
		client, err := srv.LocalClient()
		if err == nil {
			err = client.Logout(deadline)
		}
		if err == nil {
			os.Remove(filepath.Join(dir, "signout.request"))
			note("signedOut")
		} else {
			note("logoutError")
		}
		return
	}
	note("online " + name)
	run(ctx, srv, fmt.Sprint(st.Self.UserID))
}
