def Bool_or_Missing(dict_item, key):
    if key not in dict_item:
        return False
    if type(dict_item[key]) is bool:
        return dict_item[key]
    else:
        raise ValueError(
            f"Key '{key}' found in key value pairs but value is of type {type(dict_item[key])} rather than bool."
        )


def check_inputs(key, dict_to_check):
    """Helper function that checks that input values for different parameters in the MetroloJDialog initialisation are valid and raises an error if not.

    Args:
            key (str): The parameter name
            dict_to_check (dict): The dictionary to check the value against
    Returns:
            The value from the dictionary if it is valid
    Raises:
            ValueError: Raised if the value is not valid for the given parameter
    """
    try:
        output = dict_to_check[key]
    except KeyError as err:
        raise ValueError(f'{key} must be one of {dict_to_check.keys()}') from err
    return output


def dict_comparison_to_base(base_dict, comparison_dict_list, translation_dict=None):
    """Identifies what differences there are from a base dictionary there are to a provided list of dictionaries (where matching keys exist)

    Args:
            base_dict (dict): The base dictionary.
            comparison_dict_list (list[dict]): A list of dictionaries to compare against the base dictionary.
            translation_dict (dict, optional): A dictionary to translate keys from the base dictionary to the comparison dictionaries. Defaults to None.

    Raises:
            ValueError: Provided dictionaries have different values for the same key.

    Returns:
            dict: A new dictionary with the same keys as the base dictionary, but with values from the comparison dictionaries where they exist and match, or from the base dictionary where they do not exist in the comparison dictionaries.
    """
    # Used to provide any differences in the key value pairs between the bright and dark images for error checking
    errors = []
    new_dict = {}
    # Iterating through keys
    for k in base_dict:
        kT = translation_dict[k] if translation_dict and k in translation_dict else k
        value_set = set()
        # Iterating though dictionaries
        for d in comparison_dict_list:
            # Adds each unique value to set
            if kT in d:
                value_set.add(d[kT])
        # if there are multiple values for same key will raise error for it
        if len(value_set) > 1:
            errors.append(kT)
        # If there is only one value for the key, will add it to the new dictionary by selecting a "random" value
        elif len(value_set) == 1:
            new_dict[k] = value_set.pop()
        # If there are no values for the key in the comparison dictionaries, will add the value from the base dictionary to the new dictionary
        else:
            new_dict[k] = base_dict[k]
    # Raises an error if there are any keys with different values in the comparison dictionaries
    if len(errors) > 0:
        raise ValueError(f'Key Value(s) {errors} have different values in comparison dictionaries.')
    return new_dict
