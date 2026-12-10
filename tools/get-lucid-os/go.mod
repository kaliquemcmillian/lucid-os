module getlucid

go 1.24

require (
	github.com/jchv/go-webview2 v0.0.0
	github.com/jchv/go-winloader v0.0.0
	golang.org/x/sys v0.30.0
)

replace (
	github.com/jchv/go-webview2 => ../../vendor-not-included/go-webview2
	github.com/jchv/go-winloader => ../../vendor-not-included/go-winloader
	golang.org/x/sys => ../../vendor-not-included/sys
)
