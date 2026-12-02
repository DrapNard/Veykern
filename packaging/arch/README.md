# Local Arch package

From the repository root, create a local source tarball with the expected
root directory (exclude build output and Git metadata):

```sh
tar --exclude=target --exclude=.git --exclude=packaging/arch/veykern-0.1.0-alpha.2.tar.gz \
    --transform='s,^\.,veykern-0.1.0-alpha.2,' -czf /tmp/veykern-0.1.0-alpha.2.tar.gz .
cp /tmp/veykern-0.1.0-alpha.2.tar.gz packaging/arch/
cd packaging/arch
makepkg -si
```

This is a development template, not an audited release package. Verify package
names, replace `SKIP` with a release checksum, and run tests before distribution.
