Libraries in this folder under the GNU LGPL
===========================================

DeepSearch opens HEIC photos with pi-heif (BSD-3-Clause), whose package holds
two libraries under the GNU Lesser General Public License, version 3:

- libheif    https://github.com/strukturag/libheif
- libde265   https://github.com/strukturag/libde265

They are the unchanged files of the pi-heif 1.4.0 package from pypi.org
(source: https://github.com/bigcat88/pillow_heif). Each is a file of its own in
the "lib" folder (libheif-*.dll, libde265-*.dll), so you can replace it with
your own build of the same library. The LGPL's text is in LGPL-3.0.txt; it
builds on the GPL, in GPL-3.0.txt.

DeepSearch's own code is not under these licenses. Its license is in
DeepSearch.txt. Every other library and model, with its license, is in
"Third-party list.txt".
