
# Lazy imports (PEP 810), ignored before Python 3.15
from ..lazy import ALWAYS_LAZY

__lazy_modules__ = ALWAYS_LAZY

# Imports
from collections.abc import Callable
from typing import TYPE_CHECKING, Any, cast

if TYPE_CHECKING:
	import numpy as np
	from numpy.typing import NDArray
	from PIL import Image

# Functions
def image_resize[T: "Image.Image | NDArray[np.number]"](
	image: T,
	max_result_size: int,
	resampling: "Image.Resampling | None" = None,
	min_or_max: Callable[[int, int], int] = max,
	return_type: type[T] | str = "same",
	*,
	keep_aspect_ratio: bool = True,
) -> Any:
	""" Resize an image while preserving its aspect ratio by default.
	Scales the image so that its largest dimension equals max_result_size.

	Args:
		image:             The image to resize.
		max_result_size:   Maximum size for the largest dimension.
		resampling:        PIL resampling filter to use (default: Image.Resampling.LANCZOS).
		min_or_max:        Function to use to get the minimum or maximum of the two ratios.
		return_type:       Type of the return value (Image.Image, np.ndarray, or "same" to match input type).
		keep_aspect_ratio: Whether to keep the aspect ratio.
	Returns:
		The resized image with preserved aspect ratio.
	>>> # Test with (height x width x channels) numpy array
	>>> import numpy as np
	>>> array = np.random.randint(0, 255, (100, 50, 3), dtype=np.uint8)
	>>> image_resize(array, 100).shape
	(100, 50, 3)
	>>> image_resize(array, 100, min_or_max=max).shape
	(100, 50, 3)
	>>> image_resize(array, 100, min_or_max=min).shape
	(200, 100, 3)

	>>> # Test with PIL Image
	>>> from PIL import Image
	>>> pil_image: Image.Image = Image.new('RGB', (200, 100))
	>>> image_resize(pil_image, 50).size
	(50, 25)
	>>> [image_resize(Image.new("L", (width, 1)), 512).size for width in (100, 107, 1000)]
	[(512, 5), (512, 4), (512, 1)]
	>>> # Test with different return types
	>>> resized_array = image_resize(array, 50, return_type=np.ndarray)
	>>> isinstance(resized_array, np.ndarray)
	True
	>>> resized_array.shape
	(50, 25, 3)
	>>> # Test with different resampling methods
	>>> image_resize(pil_image, 50, resampling=Image.Resampling.NEAREST).size
	(50, 25)
	"""
	# Imports
	import numpy as np
	from PIL import Image

	# Set default resampling method if not provided
	if resampling is None:
		resampling = Image.Resampling.LANCZOS

	# Store original type for later conversion
	original_was_pil: bool = isinstance(image, Image.Image)

	# Work on a PIL Image from here on, converting a numpy input once.
	pil_image: Image.Image = (
		cast("Image.Image", image) if original_was_pil else Image.fromarray(cast("NDArray[np.number]", image))
	)

	if keep_aspect_ratio:

		# Get original image dimensions
		width: int = pil_image.size[0]
		height: int = pil_image.size[1]

		# Determine which dimension to use for scaling based on min_or_max function
		max_dimension: int = min_or_max(width, height)

		# Calculate new dimensions while preserving aspect ratio, in integers since a float may end just under the exact size
		new_width: int = max(1, width * max_result_size // max_dimension)
		new_height: int = max(1, height * max_result_size // max_dimension)

		# Resize the image with the calculated dimensions
		new_image: Image.Image = pil_image.resize((new_width, new_height), resampling)
	else:
		# If not keeping aspect ratio, resize to square with max_result_size
		new_image: Image.Image = pil_image.resize((max_result_size, max_result_size), resampling)

	# Return the image in the requested format
	if return_type == "same":
		# Return same type as input
		if original_was_pil:
			return new_image
		return np.array(new_image)
	if return_type != Image.Image:
		return np.array(new_image)
	return new_image

