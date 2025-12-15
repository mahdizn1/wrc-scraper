"""
Hashing utilities for file integrity verification.
"""

import hashlib
from typing import Union


def compute_file_hash(content: Union[bytes, str], algorithm: str = "sha256") -> str:
    """
    Compute hash of file content.
    
    Args:
        content: File content as bytes or string
        algorithm: Hash algorithm to use (default: sha256)
        
    Returns:
        Hex digest of the hash prefixed with algorithm name
        Example: "sha256:abc123def456..."
    """
    if isinstance(content, str):
        content = content.encode("utf-8")
    
    hasher = hashlib.new(algorithm)
    hasher.update(content)
    
    return f"{algorithm}:{hasher.hexdigest()}"


def compute_file_hash_from_path(file_path: str, algorithm: str = "sha256") -> str:
    """
    Compute hash of a file from its path.
    
    Args:
        file_path: Path to the file
        algorithm: Hash algorithm to use (default: sha256)
        
    Returns:
        Hex digest of the hash prefixed with algorithm name
    """
    hasher = hashlib.new(algorithm)
    
    with open(file_path, "rb") as f:
        # Read in chunks to handle large files
        for chunk in iter(lambda: f.read(8192), b""):
            hasher.update(chunk)
    
    return f"{algorithm}:{hasher.hexdigest()}"