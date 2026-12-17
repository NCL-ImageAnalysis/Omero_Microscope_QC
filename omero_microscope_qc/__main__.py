import json
import logging
import os
import pathlib
import shutil
import sys
import traceback
from datetime import datetime

import click
import Ice

import omero_microscope_qc
from omero_microscope_qc import detector, metroloJ_access, microscopy_metrics_access, omero_objects, utils, z_accuracy


def print_and_log(message, log_level=logging.INFO):
    """Prints a message to the console and logs it at the specified log level.

    Args:
            message (str): The message to print and log.
            log_level (int): The logging level. Default is logging.INFO.
    """
    print(message)
    logging.log(log_level, message)


def clear_empty_directories(path):
    if isinstance(path, str):
        path = pathlib.Path(path)
    for root, _dirs, _files in os.walk(path, topdown=False):
        rootpath = pathlib.Path(root)
        if rootpath != path and not any(rootpath.iterdir()):
            logging.debug('Removing empty directory: %s', rootpath)
            rootpath.rmdir()


def run_analysis(
    image,
    output_directory,
    method,
    thresholding_method='Otsu',
    center_dectection_method='centroid',
    connection=None,
    save_pdf=False,
    save_csv=False,
    save_images=False,
    use_microscopy_metrics=False,
):
    """Run QC analysis on a single image using MetroloJ, z_accuracy or detector methods, depending on the dataset it belongs to, and save the results to the specified output directory.

    Args:
            image (batch_qc.omero_objects.ImageObject): Image to be processed.
            output_directory (str): Path to the directory where output files used as attachments will be saved.
            method (str): The method to use for QC analysis.
            thresholding_method (str): The thresholding method to use. Default is "Otsu". Must be one of "Legacy", "Li", "Minimum", "Otsu".
            center_dectection_method (str): The center detection method to use. Default is "centroid". Must be one of "ellipses", "centroid", "max".
            connection (gateway.BlitzGateway): The connection to the OMERO server. Default is None, but required if ROIs need to be generated for the image.
            save_pdf (bool): Whether to save PDF reports. Default is False.
            save_csv (bool): Whether to save CSV files. Default is False.
            save_images (bool): Whether to save image files. Default is False.
            use_microscopy_metrics (bool): Whether to use the Microscopy Metrics package for PSF analysis. Default is False.
    Raises:
            KeyError: If a required key is missing from the image's key-value pairs.
            ValueError: If the value for a required key is of the wrong type or if connection is needed but not provided

    Returns:
            pathlib.Path: The output directory as a pathlib.Path object.
    """
    # Generates output directory for image based on project, dataset and image names
    project_name = image.parent.parent.name
    dataset_name = image.parent.name
    image_output_directory = pathlib.Path(output_directory) / project_name / dataset_name / image.name
    metroloj_methods = ['registration', 'drift']
    if use_microscopy_metrics:
        metroloj_methods.append('psf')

    if os.path.exists(image_output_directory):
        logging.debug('Output directory %s already exists. Deleting existing contents.', image_output_directory)
        # Clear the output directory
        shutil.rmtree(image_output_directory)

    logging.debug('Output directory for image %s (ID: %s): %s', image.name, image.id, image_output_directory)
    image_output_directory.mkdir(parents=True, exist_ok=True)
    # Need a separator at the end of the output directory string for metroloJ
    image_output_directory_str = str(image_output_directory) + os.path.sep

    generate_rois = utils.Bool_or_Missing(image.key_value_pairs, 'generate_rois')
    # Only will use/generate rois if it is in one of those two sets of key value pairs
    if utils.Bool_or_Missing(image.key_value_pairs, 'use_rois') or generate_rois:
        # Rois are only generated if there are no existing rois
        if len(image.rois) == 0:
            if generate_rois:
                # Need connection to generate ROIs as this requires reloading the image in batches to access the pixel data
                if connection is None:
                    raise ValueError('Connection object must be provided to generate ROIs.')
                print_and_log('Generating ROIs for image %s (ID: %s).', image.name, image.id)
                # Getting crop size in scaled units from key value pairs
                try:
                    crop_size = float(image.key_value_pairs['crop_size'])
                except KeyError as e:
                    raise KeyError(
                        "Crop size not found in image key value pairs. Please ensure that the image has a key 'crop_size' with the desired crop size in scaled units as the value."
                    ) from e
                except ValueError as e:
                    raise ValueError("'crop_size' value is not a valid number.") from e
                # Generates bead ROIs
                image.generate_bead_rois(crop_size, crop_size, connection)
                # Skip if that step failed to generate any ROIs
                if len(image.rois) == 0:
                    print_and_log(
                        'Failed to generate ROIs for image %s (ID: %s). Skipping analysis for this image.',
                        log_level=logging.ERROR,
                    )
                    return None
                print_and_log(
                    'Generated %s ROIs for image %s (ID: %s).',
                    len(image.rois),
                    image.name,
                    image.id,
                    log_level=logging.INFO,
                )
            else:
                # Skips analysis if no ROIs found but image is marked as using ROIs
                print_and_log(
                    'Skipping image %s (ID: %s) as marked as using ROIs but no ROIs found.',
                    log_level=logging.WARNING,
                )
                print_and_log(
                    "To generate ROIs for this image, add a key 'generate_rois' with value 'True' to the image key value pairs and ensure there is a key 'crop_size' with the desired crop size in scaled units as the value.",
                    log_level=logging.WARNING,
                )
                return None
        roi_list = image.rois
    else:
        # If not using Rois will return list with None so that at least one round of analysis will be run on the whole image without ROIs
        roi_list = [None]

    # Will still run analysis even if not using ROIs as have list with a None Value in in that case
    last_error = None
    success = False
    for roi in roi_list:
        try:
            if roi is not None:
                # Loads in just the roi tile into memory
                roi.load_tile_data()
                # Needed so multiple duplicate outputs don't have the same name if there are multiple ROIs for an image
                save_suffix = f'_ROI{roi.id}'
                print_and_log(
                    'Processing ROI %s for image %s (ID: %s) from microscope %s.',
                    roi.id,
                    image.name,
                    image.id,
                    project_name,
                )
            else:
                # No suffix needed if processing whole image
                save_suffix = ''
            # Processing with metroloJ
            if method in metroloj_methods:
                print_and_log(
                    'Processing image %s (ID: %s) from microscope %s using %s method.',
                    image.name,
                    image.id,
                    project_name,
                    method,
                )
                print_and_log('Loading image data and initialising metroloJ dialog...')
                # Builds the dialog
                Dialog = metroloJ_access.initialize_MetroloJDialog(
                    method,
                    image,
                    thresholding_method=thresholding_method,
                    center_dectection_method=center_dectection_method,
                    save_pdf=save_pdf,
                    save_csv=save_csv,
                    save_images=save_images,
                )
                print_and_log('Running metroloJ analysis...')
                # Runs the actual analysis
                metroloJ_access.execute_MetroloJ_process(
                    Dialog, image_output_directory_str, save_suffix, image.acquisition_date
                )
            # Processing with microscopy metrics
            elif (
                method == 'psf' and use_microscopy_metrics
            ):  # use_microscopy_metrics is not needed here but included for clarity
                print_and_log(
                    'Processing image %s (ID: %s) from microscope %s using %s method.',
                    image.name,
                    image.id,
                    project_name,
                    method,
                )
                print_and_log('Loading image data and running microscopy metrics...')
                microscopy_metrics_access.run_MM(
                    image, image_output_directory_str, thresholding_method, center_dectection_method
                )
            # Processing with custom z accuracy script
            elif method == 'z_accuracy':
                print_and_log(
                    'Processing image %s (ID: %s) from microscope %s using z_accuracy method.',
                    image.name,
                    image.id,
                    project_name,
                )
                z_accuracy.run_z_accuracy(image, image_output_directory_str, save_suffix=save_suffix)
            # Processing with custom detector metrics script
            elif method == 'detector':
                print_and_log(
                    'Processing image %s (ID: %s) from microscope %s using detector method.',
                    image.name,
                    image.id,
                    project_name,
                )
                image_output_directory = detector.run_detector(
                    connection, image, image_output_directory_str, save_images=save_images
                )
            else:
                raise ValueError(
                    f"Unknown method '{method}'. Method must be one of 'registration', 'psf', 'drift' or 'z_accuracy'."
                )
            success = True
            omero_microscope_qc._java['WindowManager'].closeAllWindows()
        except Exception as e:
            if roi is not None:
                print_and_log(
                    'Failed to process ROI %s for image %s (ID: %s) from microscope %s. Error: %s',
                    roi.id,
                    image.name,
                    image.id,
                    project_name,
                    str(e),
                    log_level=logging.ERROR,
                )
                logging.error(traceback.format_exc())
                # Kept so it can be re-raised if no ROI succeeds (e is cleared after the except block)
                last_error = e
            else:
                raise e
    if success:
        return image_output_directory
    elif last_error is not None:
        raise last_error
    else:
        return None


def attach_results(image, output_directory, connection, method, clear_local_output=False):
    """Used to attach all files in a folder to an image in OMERO as annotations

    Args:
            image (batch_qc.omero_objects.ImageObject): The image to which the results will be attached.
            output_directory (str or pathlib.Path): The directory containing the output files.
            connection (gateway.BlitzGateway): The connection to the OMERO server.
            method (str): The method used for processing.
            clear_local_output (bool, optional): Whether to clear the local output directory after processing. Defaults to False.
    """
    logging.debug('Attaching results for image %s (ID: %s) using method %s.', image.name, image.id, method)
    print_and_log('Attaching results to OMERO...')
    # Walks through output directory and attaches all files to the image with a tag indicating the method used for processing
    for root, _dirs, files in os.walk(output_directory, topdown=False):
        rootpath = pathlib.Path(root)
        for f in files:
            filepath = str(rootpath / f)
            logging.debug('Attaching file %s to image %s (ID: %s).', filepath, image.name, image.id)
            image.attach_annotation(connection, filepath, f'qc.{method}')

    # If enabled, will clear the output directory after processing each image to save local storage space
    if clear_local_output:
        print_and_log('Clearing local output directory...')
        shutil.rmtree(output_directory)
    print_and_log(f'Finished processing image {image.name} (ID: {image.id}).')


def reconnect_and_reload(image_list, connection_parameters, current_connection=None, group=None):
    """Attempts to reconnect to the OMERO server and reloads the given list of images. Should be used in the case of a lost connection to the OMERO server, which can happen if processing takes a long time."

    Args:
            image_list ([batch_qc.omero_objects.ImageObject]): The list of images to reload.
            connection_parameters (tuple): The parameters for connecting to the OMERO server. Should be a tuple in the form (hostname, username, password).
            current_connection (gateway.BlitzGateway, optional): The current OMERO gateway connection. Defaults to None.

    Returns:
            gateway.BlitzGateway: The reconnected OMERO gateway connection.
    """
    if current_connection is not None:
        try:  # noqa SIM105
            current_connection.close()
        except Exception:  # noqa: BLE001
            pass
    conn = omero_objects.connect(*connection_parameters, group=group)
    for image in image_list:
        logging.debug('Reloading image %s (ID: %s) after reconnecting to OMERO server.', image.name, image.id)
        image.reload(conn)
    return conn


@click.command()
@click.argument('output_directory', type=click.Path(file_okay=False, writable=True, resolve_path=True), default='.')
@click.option(
    '--config_path',
    type=click.Path(exists=True, file_okay=True, dir_okay=False, readable=True, resolve_path=True),
    required=True,
    help='Path to JSON config file containing OMERO connection details and Fiji path.',
)
@click.option(
    '--coreg_name',
    default='Coregistration',
    help="Name of datasets containing coregistration images to look for in OMERO. Default is 'Coregistration'.",
)
@click.option(
    '--psf_name', default='PSF', help="Name of datasets containing PSF images to look for in OMERO. Default is 'PSF'."
)
@click.option(
    '--drift_name',
    default='Stage',
    help="Name of datasets containing drift images to look for in OMERO. Default is 'Stage'.",
)
@click.option(
    '--z_accuracy_name',
    default='Z-drive',
    help="Name of datasets containing Z accuracy images to look for in OMERO. Default is 'Z-drive'.",
)
@click.option(
    '--detector_metrics_name',
    default='Detector',
    help="Name of datasets containing Z accuracy images to look for in OMERO. Default is 'Detector'.",
)
@click.option(
    '--thresholding_method',
    default='Otsu',
    type=click.Choice(['Legacy', 'Li', 'Minimum', 'Otsu']),
    help="Thresholding method to use for bead detection in MetroloJ. Default is 'Otsu'.",
)
@click.option(
    '--center_dectection_method',
    default='centroid',
    type=click.Choice(['ellipses', 'centroid', 'max', 'Laplacian of Gaussian', 'Difference of Gaussian']),
    help="Method to use for center detection in MetroloJ/Microscopy Metrics. Default is 'centroid'.",
)
@click.option(
    '--force_metroloj_psf',
    is_flag=True,
    default=False,
    help='Force the use of MetroloJ for PSF analysis even if Microscopy Metrics is available. Default is False.',
)
@click.option(
    '--save_pdf/--no_save_pdf',
    default=True,
    help='Whether to save the MetroloJ report as a PDF and attach to OMERO. Default is save_pdf.',
)
@click.option(
    '--save_csv/--no_save_csv',
    default=True,
    help='Whether to save the MetroloJ results as a CSV and attach to OMERO. Default is save_csv.',
)
@click.option(
    '--save_images/--no_save_images',
    default=True,
    help='Whether to save the MetroloJ output images and attach to OMERO. Default is save_images.',
)
@click.option(
    '--clear_local_output',
    default=False,
    is_flag=True,
    help='Whether to clear the local output directory after processing each image. Default is False.',
)
@click.option(
    '--memory',
    default='6g',
    type=str,
    help="Amount of memory to allocate to Fiji (e.g. '6g' for 6 gigabytes). Default is '6g'.",
)
@click.option(
    '--log_level',
    default='INFO',
    type=click.Choice(['DEBUG', 'INFO', 'WARNING', 'ERROR', 'CRITICAL']),
    help="Set the logging level for the script. Default is 'INFO'.",
)
@click.option(
    '--log_files',
    default=None,
    type=click.Path(dir_okay=True, file_okay=True, writable=True, resolve_path=True),
    help='Path to a log file to write logs to. If a directory is provided, a new log file will be created in that directory with a timestamp. If not provided, logs will be printed to the console. Default is None.',
)
@click.option('--verbose', is_flag=True, help='Print output messages to the console. Default is False.')
def main(
    output_directory,
    config_path,
    coreg_name,
    psf_name,
    drift_name,
    z_accuracy_name,
    detector_metrics_name,
    thresholding_method,
    center_dectection_method,
    force_metroloj_psf,
    save_pdf,
    save_csv,
    save_images,
    clear_local_output,
    memory,
    log_level,
    log_files,
    verbose,
):
    """Batch process microscope QC images stored in OMERO.

    Searches OMERO for unprocessed images in datasets matching the given dataset names,
    runs MetroloJ, z accuracy or detector analysis on each one and attaches the results
    back to the image in OMERO. Local output files are saved to OUTPUT_DIRECTORY.
    """

    handlers = []
    if verbose:
        handlers.append(logging.StreamHandler())

    if log_files:
        if os.path.isdir(log_files):
            log_files = os.path.join(log_files, f'{datetime.now().strftime("%Y%m%d_%H%M%S")}.log')
        handlers.append(logging.FileHandler(log_files))

    logging.basicConfig(
        level=getattr(logging, log_level), handlers=handlers, format='%(asctime)s - %(levelname)s - %(message)s'
    )

    # Gets connection details and Fiji path from config file
    with open(config_path) as f:
        config = json.load(f)
    omero_hostname = config['hostname']
    omero_username = config['username']
    omero_password = config['password']
    fiji_path = config['fiji_path']
    omero_group = config.get('group', None)
    conn_params = (omero_hostname, omero_username, omero_password)

    # Connects to the OMERO server
    try:
        conn = omero_objects.connect(*conn_params, group=omero_group)
    except ConnectionError as e:
        logging.error('Error: %s', e)
        return

    # Checks that the Fiji path is a valid directory before attempting to initialise Fiji
    if not pathlib.Path(fiji_path).is_dir():
        logging.error('Fiji path %s is not a directory. Please check the path in the config file.', fiji_path)
        conn.close()
        return

    print_and_log('Initialising Fiji...', log_level=logging.INFO)
    try:
        omero_microscope_qc.initialise(fiji_path, mode='interactive', memory=memory)
    except RuntimeError:
        print_and_log(
            'Failed to initialise Fiji. Please check the Fiji path and ensure it is correct.', log_level=logging.ERROR
        )
        conn.close()
        return
    print_and_log('Fiji initialised successfully.', log_level=logging.INFO)

    # Dictionary to map dataset names to method names for processing
    to_method_name = {
        coreg_name: 'registration',
        psf_name: 'psf',
        drift_name: 'drift',
        z_accuracy_name: 'z_accuracy',
        detector_metrics_name: 'detector',
    }
    dataset_names = [coreg_name, psf_name, drift_name, z_accuracy_name, detector_metrics_name]
    # Detector QC depends on the optional NanoImagingPack. If it is not installed, skip those images entirely
    # rather than marking each one with QC_Error, as the problem is the local install not the images.
    if not detector.NANOIMAGINGPACK_AVAILABLE:
        print_and_log(
            f'NanoImagingPack could not be imported ({detector.NANOIMAGINGPACK_IMPORT_ERROR!r}). '
            f"Images in '{detector_metrics_name}' datasets will be skipped.",
            log_level=logging.WARNING,
        )
        dataset_names.remove(detector_metrics_name)

    # Checks if Microscopy Metrics is available and sets the flag to use it for PSF analysis if so. If not, will use MetroloJ for PSF analysis.
    if microscopy_metrics_access.MICROSCOPY_METRICS_AVAILABLE and not force_metroloj_psf:
        print_and_log(
            'Microscopy Metrics package is available. Using Microscopy Metrics for PSF analysis.',
            log_level=logging.INFO,
        )
        use_microscopy_metrics = True
    elif force_metroloj_psf:
        print_and_log(
            'Force MetroloJ PSF analysis flag is set. Using MetroloJ for PSF analysis.', log_level=logging.INFO
        )
        use_microscopy_metrics = False
    else:
        print_and_log(
            f'Microscopy Metrics package is not available ({microscopy_metrics_access.MICROSCOPY_METRICS_IMPORT_ERROR!r}). Using MetroloJ for PSF analysis.',
            log_level=logging.WARNING,
        )
        use_microscopy_metrics = False

    # Searches through all projects and datasets in OMERO to find images that need to be processed.
    # This is based on whether they are in a dataset with an expected name and whether they have already been processed
    # (indicated by the presence of a key "QC_Processed" in the image key value pairs).
    # Compiles a list of images to be processed and prints out a summary of how many images were found for each method.
    needed_kv_pairs = {'QC_Processed': False, 'Skip_Analysis': False}

    to_process = []
    for microscope_project in conn.getObjects('Project'):
        project = omero_objects.OmeroObject.from_omero_entity(microscope_project, matching_kv_pairs=needed_kv_pairs)
        for dataset in project.children:
            if dataset.name in dataset_names:
                to_process += list(dataset.children)

    print_and_log(f'Found {len(to_process)} images to process.')
    print_and_log(f'Coregistration: {len([image for image in to_process if image.parent.name == coreg_name])}')
    print_and_log(f'PSF: {len([image for image in to_process if image.parent.name == psf_name])}')
    print_and_log(f'Drift: {len([image for image in to_process if image.parent.name == drift_name])}')
    print_and_log(f'Z-Accuracy: {len([image for image in to_process if image.parent.name == z_accuracy_name])}')
    print_and_log(f'Detector: {len([image for image in to_process if image.parent.name == detector_metrics_name])}')

    for index, image in enumerate(to_process):
        try:
            # Gets method string needed for processing based on the dataset the image belongs to
            method = to_method_name[image.parent.name]
            # This try except is in case connection has been lost to the OMERO server
            # This often happens when processing the previous image took a long time
            try:
                image_output_directory = run_analysis(
                    image,
                    output_directory,
                    method,
                    thresholding_method=thresholding_method,
                    center_dectection_method=center_dectection_method,
                    connection=conn,
                    save_pdf=save_pdf,
                    save_csv=save_csv,
                    save_images=save_images,
                    use_microscopy_metrics=use_microscopy_metrics,
                )
            except (ConnectionError, Ice.ConnectionLostException):
                print_and_log(
                    'Connection to OMERO server lost. Attempting to reconnect and retry...', log_level=logging.ERROR
                )
                conn = reconnect_and_reload(to_process[index:], conn_params, current_connection=conn, group=omero_group)
                image_output_directory = run_analysis(
                    image,
                    output_directory,
                    method,
                    thresholding_method=thresholding_method,
                    center_dectection_method=center_dectection_method,
                    connection=conn,
                    save_pdf=save_pdf,
                    save_csv=save_csv,
                    save_images=save_images,
                    use_microscopy_metrics=use_microscopy_metrics,
                )
            if image_output_directory is None:
                image.close()
                continue  # Skip attaching results if analysis was not completed successfully
            # This try except is in case connection has been lost to the OMERO server
            # This often happens when the processing of this image took a long time
            try:
                attach_results(image, image_output_directory, conn, method, clear_local_output=clear_local_output)
                # Marks the image as being successfully processed
                image.add_key_values(conn, {'QC_Processed': 'True'}, namespace='qc.status')
            except (ConnectionError, Ice.ConnectionLostException):
                print_and_log(
                    'Connection to OMERO server lost while attaching results. Attempting to reconnect and retry...',
                    log_level=logging.ERROR,
                )
                conn = reconnect_and_reload(to_process[index:], conn_params, current_connection=conn, group=omero_group)
                attach_results(image, image_output_directory, conn, method, clear_local_output=clear_local_output)
                # Marks the image as being successfully processed
                image.add_key_values(conn, {'QC_Processed': 'True'}, namespace='qc.status')
        # If any error occurs during processing or attaching results for an image, it will be caught here and printed out,
        # but the script will continue to the next image rather than stopping completely.
        except Exception as e:  # noqa: BLE001
            print_and_log(
                f'Failed to process image {image.name} (ID: {image.id}). Error: {str(e)}', log_level=logging.ERROR
            )
            logging.error(traceback.format_exc())
            # Searchable key value pair to find errors
            if not utils.Bool_or_Missing(image.key_value_pairs, 'QC_Error'):
                image.add_key_values(conn, {'QC_Error': 'True'}, namespace='qc.error')
            # Writes the error message and traceback to a log file in the output directory, attaches it to the image, and then removes the log file from the local system.
            error_log_path = (
                pathlib.Path(output_directory)
                / f'{datetime.now().strftime("%Y%m%d_%H%M%S")}_{image.name}_error_log.txt'
            )
            with open(error_log_path, 'w') as error_log:
                error_log.write(f'Failed to process image {image.name} (ID: {image.id}). Error: {str(e)}\n')
                error_log.write(traceback.format_exc())
            image.attach_annotation(conn, str(error_log_path), 'qc.error')
            os.remove(error_log_path)  # Remove the error log file after attaching it to the image
        # Ensures that the image is closed after processing to free up memory, even if an error occurs
        finally:
            image.close()

        # Clears empty directories in the output that may have been cleared by clear_local_output
        if clear_local_output:
            clear_empty_directories(output_directory)

    # ImageJ has a tendency to keep running causing script to never terminate properly
    # This will basically escilate up options for quitting ImageJ and the script, starting with the normal dispose method, then sys.exit() and finally os._exit() if needed to force quit without cleanup.
    try:
        print_and_log('All images processed. Closing connection to OMERO server.')
        conn.close()
        omero_microscope_qc._ij.dispose()
        sys.exit(0)
        os._exit(0)
    except Exception:  # noqa: BLE001
        pass


if __name__ == '__main__':
    main()
