"""Present embedded quote images to the existing bounded image pipeline.

Only local chains are inspected. No fetching of unrelated history, no mutation
of the incoming event or Reply, and no extra model calls outside that pipeline.
"""
import copy
from astrbot.api.message_components import Image, Plain, Reply


def image_key(image):
    value = getattr(image, 'url', None) or getattr(image, 'file', None)
    return ('ref', str(value)) if value else ('object', id(image))


def expand_quoted_images(chain, max_depth=3, max_nodes=256):
    output = []
    seen_images = set()
    visited = set()
    remaining = max_nodes

    def collect(components, depth):
        nonlocal remaining
        images = []
        if depth > max_depth or not isinstance(components, (list, tuple)):
            return images
        for component in components:
            if remaining <= 0:
                break
            remaining -= 1
            if isinstance(component, Image):
                images.append(component)
            elif isinstance(component, Reply) and id(component) not in visited:
                visited.add(id(component))
                images.extend(collect(getattr(component, 'chain', None), depth+1))
        return images

    for component in chain:
        if isinstance(component, Image):
            key = image_key(component)
            if key not in seen_images:
                seen_images.add(key)
                output.append(component)
        elif isinstance(component, Reply):
            visited.add(id(component))
            images = collect(getattr(component, 'chain', None), 1)
            if not images:
                output.append(component)
                continue
            fresh = []
            for image in images:
                key = image_key(image)
                if key not in seen_images:
                    seen_images.add(key)
                    fresh.append(image)
            # Pydantic v1's copy.copy shares __dict__; use its model copy
            # so local normalization never empties the actual quote chain.
            if hasattr(component, 'model_copy'):
                quote = component.model_copy(deep=False)
            elif hasattr(component, 'copy'):
                quote = component.copy(deep=False)
            else:
                quote = copy.deepcopy(component)
            quote.chain = []
            if not (getattr(quote, 'message_str', '') or '').strip():
                quote.message_str = '[图片]' if fresh else '[图片，已在本消息提供]'
                quote.text = quote.message_str
            output.append(quote)
            if fresh:
                output.append(Plain('[上述引用中的图片：'))
                output.extend(fresh)
                output.append(Plain(']'))
        else:
            output.append(component)
    return output
