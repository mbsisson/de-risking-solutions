###############################################################################
# Entry module for drsk code. Contains functions:
# - drsk_read_config: reads config file
# - drsk_read_instancefile: reads instance file
# - drsk_start: ENTRY POINT. Prepares data, runs the algorithm and writes cut and solution files
#
# Blake Sisson mbs2246@columbia.edu
# 12/09/2026
###############################################################################
from drsk_utils import breakexit
from drsk_versioner import stateversion
from drsk_init import drsk_initialize
from drsk_filemanager import drsk_read_config, drsk_read_instancefile, drsk_read_solfile, drsk_write_cutfile, drsk_write_alldata, drsk_write_solfile
from drsk_ampl import drsk_read_model, drsk_readandstore_model, drsk_init_cuts
from drsk_gurobi import drsk_store_model
from drsk_algo import drsk_algoLoop


def drsk_read_config(log, filename):
    '''Call parser function to read given config file'''
    return drsk_read_config(log, filename)

def drsk_read_instancefile(log, filename):
    '''Call parser function to read given instance file'''
    return drsk_read_instancefile(log, filename)


def drsk_start(logger,
               param_file,
               mod_file,
               lp_file,
               sol_file,
               sol_file_out,
               cut_file_in,
               cut_file_out,
               ref_sol_file,
               param_override_dict=None):
    """Wrapper for the SOFTMAX-ADVERSARIAL algorithm. ENTRY POINT for the program!
    Prepares all data (algorithm, model, structure), runs the algorithm, and writes cut and solution files.
    
    Parameters
    ----------
    logger : DanoLogger
        The logging object to use.
    param_file : str
        Parameter file path.
    mod_file : str
        Model file path.
    lp_file : str
        LP file path.
    sol_file : str
        Solution file path.
    sol_file_out : str
        Output solution file path.
    cut_file_in : str
        Input cut file path.
    cut_file_out : str
        Output cut file path.
    ref_sol_file : str
        Reference solution file path.
    param_override_dict : dict, optional
        A dictionary of all parameter values to use instead of those in the parameter file.
        
    Returns
    -------
    str
        A string indicating the result of the algorithm.
    """
    logger.joint("Start drsk program.\n")
    stateversion(logger)

    # Initialize problem data 
    alldata = drsk_initialize(logger,
                              param_file,
                              mod_file,
                              lp_file,
                              sol_file,
                              sol_file_out,
                              cut_file_in,
                              cut_file_out,
                              ref_sol_file,
                              param_override_dict)
    if alldata['breakpoints']: breakexit('Done initializing all data')

    # If no lp file, use AMPL to parse
    if lp_file == 'NONE':
        # Read problem into AMPL and store problem data and risk structure
        drsk_readandstore_model(alldata)

    # If lp file provided, use Gurobi to parse (FASTER!!!)
    else:
        # Read problem into AMPL
        drsk_read_model(alldata)
        if alldata['breakpoints']: breakexit('Done reading problem')

        # Store problem data and risk structure
        drsk_store_model(alldata)
        if alldata['breakpoints']: breakexit('Done parsing problem')

    # Add cut placeholders to AMPL model
    try:
        drsk_init_cuts(alldata)
    except RuntimeError as e:
        logger.joint("Error adding cut placeholders to model: %s\n"%str(e))
        logger.joint(" --> File likely too large (%s)\n"%alldata['MODFILE'])
        return "An error occured: %s\nFile likely too large (%s)\n"%(str(e), alldata['MODFILE'])
    if alldata['breakpoints']: breakexit('Done adding cuts placeholders to model')

    # Writing alldata to file, for debugging
    drsk_write_alldata(alldata, "alldata.json")

    # Initialize solution if a sol file is provided
    if sol_file != 'NONE':
        objval, input_dict = drsk_read_solfile(logger, alldata['SOLFILE'])

        if input_dict:
            alldata['algo_data']['soln_provided'] = 1

            # Initialize all variables to zero then overwrite those from the solution file
            alldata['algo_data']['soln_vector_dict'] = {varname: 0.0 for varname in alldata['prob_data']['variables']}
            alldata['algo_data']['soln_vector_dict'].update(input_dict)

            alldata['algo_data']['cost'] = objval
            alldata['algo_data']['Phi_L'] = 0

    # Initalize referense solution if provided
    if ref_sol_file != 'NONE':
        _, input_dict = drsk_read_solfile(logger, alldata['REFSOLFILE'])

        # Initialize all variables to zero then overwrite those from the solution file
        alldata['algo_data']['ref_soln_dict'] = {varname: 0.0 for varname in alldata['prob_data']['variables']}
        alldata['algo_data']['ref_soln_dict']['Phi_L'] = 0.0
        alldata['algo_data']['ref_soln_dict']['Phi_max'] = 0.0
        alldata['algo_data']['ref_soln_dict'].update(input_dict)

    # Run algorithm
    result_str = drsk_algoLoop(alldata)

    # Write cut file
    drsk_write_cutfile(alldata, cut_file_out)

    # Write solution file
    drsk_write_solfile(alldata, sol_file_out)

    # Check reference solution with added cuts TODO: need to define existing auxiliary variables for ref soln
    # if alldata['algo_data']['ref_soln_dict']:
    #     logger.joint("\nChecking reference solution...\n")
    #     drsk_set_soln(alldata, alldata['algo_data']['ref_soln_dict'])
    #     drsk_check_soln(alldata)

    # Result result string
    logger.joint("Finished drsk program.\n")
    return result_str