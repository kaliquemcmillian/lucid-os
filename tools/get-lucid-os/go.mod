module getlucid

go 1.24

require (
	github.com/jchv/go-webview2 v0.0.0
	github.com/jchv/go-winloader v0.0.0
	golang.org/x/sys v0.30.0
)

replace (
	github.com/jchv/go-webview2 => ./_deps/go-webview2
	github.com/jchv/go-winloader => ./_deps/go-winloader
	golang.org/x/sys => ./_deps/sys
)
