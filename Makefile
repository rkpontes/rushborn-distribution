.PHONY: macos-check macos-build macos-validate macos-publish macos-release
macos-check:
	bash tools/local-macos-release.sh check
macos-build:
	bash tools/local-macos-release.sh build
macos-validate:
	bash tools/local-macos-release.sh validate
macos-publish:
	bash tools/local-macos-release.sh publish
macos-release:
	bash tools/local-macos-release.sh release
