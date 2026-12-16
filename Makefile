SHELL := /bin/bash
.DEFAULT_GOAL := help
.PHONY: help build check
help:
	@printf '%s\n' 'make build  Build Debian 12 ARM64 rootfs' 'make check  Validate shell syntax and repository layout'
build:
	./build.sh
check:
	./scripts/check.sh
