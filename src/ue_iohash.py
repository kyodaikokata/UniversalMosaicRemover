"""Portable BLAKE3-160 for UE IoHash. Input here is a bounded mesh package."""
import struct

IV = (0x6A09E667,0xBB67AE85,0x3C6EF372,0xA54FF53A,0x510E527F,0x9B05688C,0x1F83D9AB,0x5BE0CD19)
PERM = (2,6,3,10,7,0,4,13,1,11,12,5,9,14,15,8)
MASK = 0xffffffff


def compress(cv, words, counter, length, flags):
    v = list(cv) + list(IV[:4]) + [counter & MASK, counter >> 32, length, flags]
    def rotate(x, n):
        return ((x >> n) | (x << (32-n))) & MASK
    def mix(a,b,c,d,x,y):
        v[a]=(v[a]+v[b]+x)&MASK
        v[d]=rotate(v[d]^v[a],16)
        v[c]=(v[c]+v[d])&MASK
        v[b]=rotate(v[b]^v[c],12)
        v[a]=(v[a]+v[b]+y)&MASK
        v[d]=rotate(v[d]^v[a],8)
        v[c]=(v[c]+v[d])&MASK
        v[b]=rotate(v[b]^v[c],7)
    for _ in range(7):
        for j,indices in enumerate(((0,4,8,12),(1,5,9,13),(2,6,10,14),(3,7,11,15),
                                    (0,5,10,15),(1,6,11,12),(2,7,8,13),(3,4,9,14))):
            mix(*indices,words[2*j],words[2*j+1])
        words=[words[i] for i in PERM]
    return tuple(v[i]^v[i+8] for i in range(8))


def io_hash(data):
    def subtree(first, chunks):
        if chunks > 1:
            left = 1 << ((chunks-1).bit_length()-1)
            words = compress(*subtree(first,left)) + compress(*subtree(first+left,chunks-left))
            return IV, words, 0, 64, 4
        chunk=data[1024*first:1024*(first+1)]
        cv=IV
        for offset in range(0,max(len(chunk),1),64):
            block=chunk[offset:offset+64]
            flags=int(offset==0)
            words=struct.unpack("<16I",block.ljust(64,b"\0"))
            if offset+64>=len(chunk):
                return cv,words,first,len(block),flags|2
            cv=compress(cv,words,first,64,flags)
    cv,words,counter,length,flags=subtree(0,max(1,(len(data)+1023)//1024))
    return struct.pack("<8I",*compress(cv,words,counter,length,flags|8))[:20]

