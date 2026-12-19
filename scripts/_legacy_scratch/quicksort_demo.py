def quicksort(arr):
    """Return a new sorted list using quicksort."""
    if len(arr) <= 1:
        return arr
    pivot = arr[len(arr) // 2]
    left = [x for x in arr if x < pivot]
    middle = [x for x in arr if x == pivot]
    right = [x for x in arr if x > pivot]
    return quicksort(left) + middle + quicksort(right)


if __name__ == "__main__":
    data = [5, 3, 8, 1, 9, 2, 7]
    sorted_data = quicksort(data)
    print(f"Original: {data}")
    print(f"Sorted:   {sorted_data}")