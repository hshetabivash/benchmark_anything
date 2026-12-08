import struct
import sys

words = [word for (word,) in struct.iter_unpack("<I", sys.stdin.buffer.read())]
end = 1 + words[0]
keys = words[1:end]
print(sum(event in keys for event in words[end:]))
